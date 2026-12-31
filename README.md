<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/icon-dark.svg">
    <img src="assets/icon.svg" alt="finolabs-vibecode icon: a winking robot face between code brackets" width="88">
  </picture>
</p>

<h1 align="center">finolabs-vibecode</h1>

<p align="center"><strong>Make your coding agents work like a senior team, automatically.</strong><br>
Depth routing, cross-agent delegation and review gates for Claude Code, Codex and Antigravity. Scripts check the evidence for plugin merges, and some opt-in hooks enforce limits. Agents follow the rest as guidance.</p>

<p align="center">
  <a href="https://github.com/finolabs/vibecode/releases/latest"><img src="https://img.shields.io/github/v/release/finolabs/vibecode" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/finolabs/vibecode" alt="License: MIT"></a>
  <a href="https://github.com/finolabs/vibecode/actions/workflows/validate.yml"><img src="https://github.com/finolabs/vibecode/actions/workflows/validate.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="#claude-code"><img src="https://img.shields.io/badge/Claude%20Code-plugin-7FE2CE" alt="Claude Code plugin"></a>
  <a href="#codex"><img src="https://img.shields.io/badge/Codex-plugin-7FE2CE" alt="Codex plugin"></a>
  <a href="#antigravity"><img src="https://img.shields.io/badge/Antigravity-plugin-7FE2CE" alt="Antigravity plugin"></a>
</p>

<p align="center">vibecode by FINOLABS (plugin <code>finolabs-vibecode</code>) is a set of Agent Skills for AI code review, security review and task delegation in Claude Code, Codex and Antigravity. On Claude Code, at session start it loads about 2,400 tokens from model-invoked skill descriptions, two agent descriptions and a short status note. Four of the skills are user-invoked only.</p>

<p align="center"><strong><a href="https://finolabs.io/finolabs/vibecode/">vibecode on finolabs.io</a></strong> · more from <a href="https://finolabs.io/">FINOLABS</a></p>

<p align="center">
  <img src="assets/banner.png" alt="Banner: Vibecode, make your coding agents work like a senior team, automatically. A request to add rate limiting to the login endpoint leads to a router receipt with depth NORMAL, an approved code review, an approved security review and MERGE OK." width="920">
</p>

## What you get

- **The right depth for every task.** A typo fix stays quick. A risky change gets a plan, a failing test first and a security review. (`coding-router`)
- **The right agent for each job.** Tasks go to Claude Code, Codex or Antigravity by the decision matrix (or the older assignment matrix) you set and the quota each has left. (`delegate`)
- **No agent approves its own work.** A reviewer in a fresh context, from another model family whenever one is available (a same-family fallback is disclosed; a higher model may review a lower model of its own family, when you give it the review role or ask for it), posts the reviews the change's files need, pinned to the exact commit (code and security for code and instruction files, one docs review for a docs-only change, a UI review beside them for additions, edits or renames of UI files), and the plugin's merge gate requires approval of every required kind on that commit, including coverage carried from qualifying base merges and reviewed units in the version flow. (`review-gate`, `security-review-gate`, `ui-review-gate`)
- **Proof, not "done".** Tests run once per layer and a passing receipt for the head is required before work counts as finished: a delegated worker's own test run writes it, and the coordinator reads it instead of rerunning the tests. (`verify`)

Built with itself: from 2 to 13 November 2026, 263 pull requests merged in this repository, 255 of them with a posted code and security review, and 104 were sent back for rework at least once before they merged.

## How it differs from the hosts' own agents

Subagents, Claude Code agent teams, Antigravity `/swarm`, `/loop`, `/goal` and scheduled runs split and continue the work inside one task. finolabs-vibecode works around the task, across all three hosts. They work together: a delegated agent may still use its host's subagents.

| | Host features | finolabs-vibecode |
| --- | --- | --- |
| What it is | Helpers inside one host: split one task among agents, or keep an agent taking turns. | A practice around each task: routing, delegation, proof, review and merge gates, on Claude Code, Codex and Antigravity. |
| Who picks the agent | The host or your prompt, among that vendor's models. | Your decision matrix (or assignment matrix) and each family's remaining quota, across vendors (`delegate`). |
| What proof is required | Whatever the prompt asks for. | Targeted tests run once, by the delegate, with a passing receipt bound to the checkout's head (`verify`). |
| Who reviews | Whatever the prompt sets up, within one vendor (`/swarm` includes a verifier). | A fresh-context reviewer from another model family when one is usable, with results pinned to the commit. Grouped units are reviewed at the tested version unless the owner asks to bring review forward. |
| What may merge | Nothing merge-specific: permissions, hooks and sandboxes bound what an agent may run. | `merge_check.py` must pass. A release pull request needs review coverage, full-suite proof and every required approval at its head, including security. A release merge needs your approval, or auto-merge when you turned it on. |
| What survives the session | Little: results return to the caller; an agent team's config ends with the session (its task list stays on disk), and a Claude Code subagent's optional `memory` persists. | A dispatch ledger, verification receipts, and review markers on the pull request. |

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/host-vs-vibecode-dark.png">
    <img src="assets/host-vs-vibecode-light.png" alt="The host uses subagents, teams, loops, goals and schedules inside a task. finolabs-vibecode routes work across vendors and checks the worker’s tests and receipt at its head. A standalone pull request carries its required checks and reviews at its own head. In release flow, writers test grouped units once while building. A grouped unit pull request merges into the release branch without owner approval on a clean merge and a passed build or syntax check. The pull request gets no separate test run or review. On the owner's request, Unit review level: Large brings review forward. Full units keep their required reviews. After all units merge, the full suite, including end-to-end tests, runs before one review pass over every commit, of the kinds the gate names. Version code review can split into parts at the same head. All parts must approve. An eligible independent host subagent can review when regular independent routes are unavailable. Fixes get a focused review and test run. After the last fix, the full suite runs again at the final head before main. Full units and standalone pull requests use owner approval or eligible auto-merge. The release pull request needs owner approval or eligible auto-merge. This repository also runs a hosted drift check on its own release pull request into main." width="920">
  </picture>
</p>

Host by host, with links to each host's documentation and how `afk` relates to loops, goals and scheduled runs: [How it compares](docs/how-it-compares.md).

## Install at a glance

Run the commands for your host, then open a new chat. See [Install](#install) for trust, verification and single-skill options.

**Claude Code** (in chat):

```text
/plugin marketplace add finolabs/plugins
/plugin install finolabs-vibecode@finolabs
```

**Codex** (in a terminal):

```bash
codex plugin marketplace add finolabs/plugins
codex plugin add finolabs-vibecode@finolabs
```

**Antigravity** (in a terminal):

```bash
agy plugin install https://github.com/finolabs/vibecode/tree/v0.4.8
```

## How a change flows

The router sets depth and gates, and verify checks the worker’s tests and receipt. A standalone pull request carries its required checks and reviews at its head. In release flow, grouped units merge on `LIGHT UNIT MERGE OK` at their checked head. Full units use your approval or eligible auto-merge. The release pull request needs full-suite proof, review coverage, all required approvals, and your go or auto-merge.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/request-to-merge-dark.png">
    <img src="assets/request-to-merge-light.png" alt="A coding request goes through shape if needed, then routing, a draft pull request and implementation. In auto mode the coordinator routes each task and records a dispatch before handing it off. Delegate picks the install, model and effort. Verify checks the worker’s targeted tests and receipt at its head and sends missing proof back. A standalone pull request carries its required checks and reviews at its own head. In release flow, writers test grouped units once while building. A grouped unit pull request merges into the release branch without owner approval on a clean merge and a passed build or syntax check. The pull request gets no separate test run or review. On the owner's request, Unit review level: Large brings review forward. Full units keep their required reviews. After all units merge, the full suite, including end-to-end tests, runs before one review pass over every commit, of the kinds the gate names. Earlier qualifying code approvals cover the commits they reviewed. Version code review can split into parts at the same head. All parts must approve. An eligible independent host subagent can review when regular independent routes are unavailable. Fixes get a focused review and test run. After the last fix, the full suite runs again at the final head before main. The release gate requires review coverage, clean full-suite proof and security approval at its head. This repository also runs a hosted drift check on its own release pull request into main. The coordinator runs merge_check.py, pins the merge to the checked head and follows tidy cleanup. Full units use owner approval or eligible auto-merge. The release merge needs your go or eligible auto-merge. Backlog completeness precedes tag and publication, which wait for your approval." width="920">
  </picture>
</p>

## How much runs on its own

**In plain words.** finolabs-vibecode gives your AI coding assistant (Claude Code, Codex or Antigravity) instructions and local checks for planning, review and verification. The assistant decides how careful to be, arranges a second look and reports what it checked. Following the instructions is advisory unless a script, gate or host setting enforces the step. You describe what you want; the assistant can guide the technical steps.

**What you hand over, and what stays with you.** You hand over the task. Once set up, the assistant handles the routine within the task and the permissions you give it: it plans, picks how careful to be, runs what it built and arranges a second look at the change. It uses `advisor` for one second opinion or a committee, `delegate` for task coordination, `handoff` to wrap up or save when you ask, and `tidy` for proactive handover saves and shared decisions. It asks you when a decision or action needs your approval, and it tells you what it could not verify. You can change how much runs on its own: see [Bricks, not a framework](#bricks-not-a-framework).

## Start here (you)

On Codex, use `$` instead of `/` for every skill command below. Claude Code and Antigravity use `/`.

1. **Ask your AI assistant to install it.** Paste this into your assistant's chat: "Install https://github.com/finolabs/vibecode for me, and explain each step before you do it."
2. **Open a new chat.** Plugins load when a chat starts.
3. **Open plugin help.** Type `/finolabs-vibecode:help` on Claude Code, `$help` on Codex or `/help` on Antigravity. On Claude Code the full name avoids the host's own `/help`. It tells you in plain words where to start, and you can ask it anything about the plugin.
4. **Type `/setup`.** Choose Default for one screen and one approval, or Advanced to review individual grants. In a repository, type `/setup project` too. Nothing changes without your yes.
5. **Check that setup worked.** Type `/setup doctor`. It reads your setup, says in plain words what will run on its own and what will ask you first on your host, and lists what is missing. It compares recorded local plugin versions and tells you where to run `/update` when they differ. When the auto gate is on, the doctor checks whether it loads. Its limits block shows where the effective values came from and warns about approved check wrappers with a possible load gate. Anything it cannot see from files, it marks unverified.
6. **Say what you want to build, in your own words.** For example: "I run a small shop and want a page that tracks my stock and turns red when an item runs low." The assistant plans it, builds it, checks it and tells you where to see it.
7. **Later, once you have a first result:** type `/setup instructions` to teach your assistants how you like to work (on Codex, type `$setup instructions` right after step 4), and `/finolabs-vibecode:status` to see repository progress.

## Words you may see

| You may see | It means |
| --- | --- |
| depth (MIN, NORMAL, DEEP) | how careful the assistant is being: a quick tweak, a normal change or a big one |
| review, security review | a second pair of eyes before a change counts, and a safety check for private data and logins |
| commit | a save point |
| pull request | a proposal to add a change to a project |
| branch, worktree | a separate copy to try things safely |
| Spec Kit | a way of writing a plan before building |
| delegate, agent | another AI helper |

The quickest install: give your coding agent this repository's link and ask it to install the plugin. The next section tells it how.

## For AI agents: install and set up

You were given this repository's link to install it for the user. Follow these steps in order.

1. **Find your host**: Claude Code, Codex, Antigravity, or another agent that reads Agent Skills.
2. **Confirm with the user before installing.** The install changes their agent configuration for every project. Offer the whole plugin by default; it carries the skills, the agents, the session reminder and the hooks for the optional usage metrics (off until the user consents). Offer single skills as the alternative (see [Single skills, any agent](#single-skills-any-agent)). Install only one of the two for an agent, since both together list every skill twice.
3. **Check for an existing install first**: run `claude plugin list` and `claude plugin marketplace list` (or `codex plugin list` and `codex plugin marketplace list` on Codex, or `agy plugin list` on Antigravity). If `finolabs-vibecode` is already installed from another catalog, such as `finolabs-vibecode@finolabs-vibecode`, or Codex lists the older `Finolabs` catalog, stop and ask the user before switching: two installs list every skill twice, and on Codex the older catalog shares a cache folder with `finolabs`. The [finolabs/plugins README](https://github.com/finolabs/plugins#codex) has the migration.
4. **Install from a shell** with your host's commands:

   | Host | Commands |
   | --- | --- |
   | Claude Code | `claude plugin marketplace add finolabs/plugins`, then `claude plugin install finolabs-vibecode@finolabs` |
   | Codex | `codex plugin marketplace add finolabs/plugins`, then `codex plugin add finolabs-vibecode@finolabs` |
   | Antigravity | `agy plugin install https://github.com/finolabs/vibecode/tree/v0.4.8` |
   | Other agents | `npx skills add https://github.com/finolabs/vibecode/tree/v0.4.8 -a <agent>` |

5. **Verify** that `claude plugin list`, `codex plugin list` or `agy plugin list` shows `finolabs-vibecode`. Report the command output to the user, and report any failure as it is.
6. **Hand over to the user.** Plugins load when a session starts. Tell the user, in one message and in this order: open a new session; type `/finolabs-vibecode:help` (`$help` on Codex); then `/setup` (`$setup` on Codex), and `/setup project` in a repository. Only the user can start these, because setup interviews them before it writes host config and instructions. Tell them `/setup instructions` (choose user scope for their working contract) comes after their first result, or right after setup on Codex.
7. **After the first result, offer companion guidance and show install commands only when requested:** [Matt Pocock's skills](https://github.com/mattpocock/skills) and [Cloudflare's `security-audit`](https://github.com/cloudflare/security-audit-skill) (see [Works well with](#works-well-with)). Every skill works without them.

Done when the plugin is listed by your host and the user knows the order: `/finolabs-vibecode:help`, `/setup`, a first real task, `/setup instructions` (immediately after setup on Codex), then `/finolabs-vibecode:status` later.

### For AI agents: working with a new user

- **Start coding work with `coding-router`.** On Claude Code and Codex a session-start reminder prompts it (unless Routing is off, and Codex hooks need the user's trust) and on Antigravity an always-on rule does; on Codex the user's instructions should also point at it (`$setup instructions`). In Delegation mode `auto`, coordinate and route work before it starts. Follow [`delegate` "Keep or hand off"](skills/delegate/references/route.md#keep-or-hand-off). Before branching or opening a pull request, check for the unit’s open integration branch.
- **A user who says they are new to coding or not technical** should type `/finolabs-vibecode:help` first: it loads the plain-language register, and you keep it for the rest of that conversation. Suggest it once; never start setup for them.
- **Speak in everyday words, lead with the result, and ask only the user's own decisions.** Every check and gate still runs; only the wording changes.


## Skills

The plugin has **20 skill folders**: 16 model-invoked skills and 4 marked user-only on Claude Code. Invocation-policy parity on Codex and Antigravity remains unverified. Skill names carry no prefix since 0.2.5, and the older `fnl-` names were removed in 0.3.2: type `/setup`, not `/fnl-setup`. In 0.4.0 the unused restore point and pause skills and the last older names (the aliases of `help`, `afk`, the pause skill and `tidy`) were removed with no alias, and `checks` was renamed `verify` with no alias (`/setup checks` is now `/setup verify`; script and stored data names stay). `/setup doctor` lists any old name left in your instruction files with its new one, or says the skill was removed.
On Claude Code, `/finolabs-vibecode:<name>` names a skill exactly; type `/finolabs-vibecode:help` and `/finolabs-vibecode:status` in full, because the host has its own `/help` and `/status`. Only the user can start `setup`, `update`, `help` and `afk` (`/setup` on Claude Code and Antigravity, `$setup` on Codex). The grouping below is documentation only: the agent also loads `handoff` directly through `delegate`, proposes `advisor` for one opinion or a committee for the user to approve, and loads the skills in the second table when the situation calls for them.

**Skills you type**

| Skill | Use it when |
| --- | --- |
| `setup` | Three commands. `/setup` and `/setup project` offer Default (one screen and one approval) or Advanced (settings and separate grants) for user and project scope. Project Git setup handles excludes, local config, shared ignore lines and stale hooks; `/setup doctor` changes no setting, reports where each machine setting is read from and offers one fix per finding, including moving machine settings from `host.md` into `settings.json`. A sentence after `/setup` changes one thing; the older words (`instructions`, `scan`, `mode` and the feature names) still work. `instructions` drafts instruction files with approval per file, including a project `CLAUDE.md` companion importing `AGENTS.md`, after listing lines in existing files that would stop `afk` or `delegate`; setup installs nothing. |
| `update` | Showing installed and cached available versions, updating to the latest official release through the host after a clear yes (`dev` for the development build), then walking a checklist of what the new version adds; `whats-new` only shows that list. Also targets or pins a chosen version, skips a release, or stops update notices. |
| `status` | Reporting this repository’s progress in chat: tasks done and total per feature, what unfinished work waits on, open pull requests, open delegated runs and seven days of delegation counts. The kept count needs usage metrics on. Ask about progress to let the agent run it, or type `/status`. The report writes and publishes nothing. |
| `help` | Plugin help: you are new and do not know where to start, want to know what the plugin holds, or have a question about a skill, agent or script; it gives the first steps, lists the contents, explains the piece you name, or maps your situation to the next command, including companion skills from other packs. It answers questions; it does not ask another agent. |
| `afk` | Start a time-boxed lease for the repositories you tick. `/afk start` gathers candidate work and interviews you about blockers before starting, then seeds each covered repository's queue and answers and wakes its coordinator where the host supports it. `/afk repos` lists the local registry. In a covered repository the agent checks each action with `afk.py check`, honours the credential floor and guards, and uses the away decision ladder. A repository you tick has full authority unless you name limits; publishing needs your recorded yes (a rule agents follow, not a lock). Claude Code's question, stop and permission hooks apply only there. The host owns command permissions and the sandbox. `/afk stop` ends the lease and groups merges, decisions and parked work by repository. See [afk](skills/help/references/skills/afk.md) for setup and the merge gate. |
| `advisor` | Getting one second opinion from another model family, or convening two contrasting families for root-cause analysis and a plan when stuck or looping; both are read-only and spend quota, with approval governed by their procedure. `/advisor goal` checks whether work is on course for its goal, and answers the proportion question `coding-router` asks on an over signal with `continue`, `narrow` or `stop`. During an away lease its choose mode returns exactly one of the given options, or `none`. |
| `shape` | Brainstorming, discussing or stress-testing an idea, plan or design, or unclear requirements before building: an interview in rounds where each question waits for the decisions it depends on and comes with a recommended answer, through the host's native question tool; nothing is acted on until you confirm the result. It runs first; `grilling` (`/grill-me`) runs when `shape` is missing or you ask for it by name. |
| `tidy` | Keeping sessions healthy: naming the session, context pressure, phase changes, stale titles, delegated worktree and session cleanup, proactive handover saves at milestones and low quota, and remembering or recalling decisions, lessons and project state in the knowledge base you already use; code facts stay in the repository. Opt-in Claude Code/Antigravity context snapshots, or the on-request Claude Code/Codex context probe, feed the compaction steward; on Codex a single band (85% by default) prompts the agent to save a handover and continue while Codex handles compaction. Where the host has a switch, the agent turns a session's remote access off before archiving it; the coordinator archives eligible idle sessions it started in the repository. Nothing deletes a transcript. |
| `handoff` | Dispatch one task, save progress through `tidy`, stop outgoing work for one repository or all coordinators (advisory), or survey and take over selected repositories in a replacement host. |
| `brief-review` | Reading a business brief, PRD, requirement or spec someone handed over, or a vibebiz package, from the tech side: explains it, finds gaps and contradictions, assesses risk and feasibility, sizes it as an estimate, recommends cuts and an order, offers to save `tech-review.md` beside it, and proposes going back to the business side or building; it starts neither. On a brief that uses AI, personal data or money, or that it sizes L or larger, it also runs `advisor`, which reads the whole folder. |

**Skills agents use on their own**

| Skill | Use it when |
| --- | --- |
| `coding-router` | Starting or resuming coding work: one pull request per unit, per-task delegation decisions in auto mode, depth (MIN, NORMAL, DEEP), review and security gates, proof, the stop-before-a-third-fix checkpoint, and a workflow path for Spec Kit (with its depth gate, which also governs `specify workflow` runs), mattpocock/skills, obra/superpowers, or none. |
| `delegate` | Handing work to other agents (Claude Code, Codex, Antigravity, ZCode; see [Supported agents](#supported-agents)) and running it, coordinated from whichever one you run in: grading on five levels (budget, run form, who accepts), routing by agent, model and effort through one resolver (`decision_matrix.py resolve`, called by `route_pick.py`) over your matrix or its built-in default cells, with a dated capability map generated from its catalog, the host-model judge, quota fallback, parallel runs up to the limit you set for each project, across any mix of agent families, time budgets, liveness from artifacts, the heavy-job lock, verify-before-accept, handover and the dispatch ledger; running a spec as a coordinator with one app session per task, standby sessions and review gates; once a finished run's branch merges, its clean, pushed worktree is removed in the background (`FNL_WORKTREE_CLEAN=manual` or `off` stops that); one-shot runs (reviews, advice, small tasks) save no session (`codex exec --ephemeral`, `claude -p --no-session-persistence`), and `ledger.py codex-threads` prints the `codex archive` command for an accepted Codex run's saved session. |
| `verify` | Picking how much testing a change needs (levels 0 to 4, the lowest that answers an open question), choosing targeted tests, checking current-head verification receipts, completing host/judge criterion checks and deciding whether to accept reported work; the coordinator keeps the verdict. Also runs a repository's stored checks locally (`checks.py run`; agents save the list, or ask first when Check lists is off; every check, light ones included, queues for the heavy-job lock), and covers a cheaper CI workflow and what CI minutes cost. |
| `review-gate` | Independent review before merge. Blocks on broken criteria, rules or regressions, and security findings under the [review stance rule](skills/review-gate/references/convergence.md). Defer new orchestration layers without a baseline and observed improvement (advisory). Dispositions, numbered blockers and earlier-finding rulings keep rework scoped; a stalled review stops for the owner. |
| `security-review-gate` | A change touches auth, permissions, private data, untrusted input or payments: a permission-boundary review, with negative tests proving that not even a record's existence leaks. |
| `ui-review-gate` | Reviews web pages, app screens, slides, artifacts and data visualizations from rendered images and source, and leads an agent that improves or builds one to first understand its users, goal and situation, then to the fix it needs: polish, a new look or a new structure, from two or three options you choose from. It checks for AI slop and visible defects against the task and any supplied spec or moodboard. It retains the WCAG 2.2 AA, responsive, form and design audit modes, including read-only browser measurements where applicable. Grid mode measures alignment on an 8 px grid three ways: an overlay on the real page, the computed boxes, and a local, standard-library analysis of the screenshot, plus a vision model from another family that judges the captures with those measurements. A known CSS framework (Tailwind, Bootstrap, IBM Carbon, Atlassian tokens) sets the grid profile; the reviewer combines the readings. Missing or wrong images block the visual verdict. `merge_check.py` still requires an approving `kind=ui` review for additions, edits or renames of UI files and diagram sources. Deletions need code and security. Assign `ui-review` in `/setup delegation` to a family strong at interpreting images. Without an assignment, the code reviewer runs it. |
| `commit-messages` | Committing, writing a pull request description, or working with branches: atomic commits, imperative subjects, no secrets or build output, the host attribution trailer, and the branch flow (naming, base, sync, conflicts, merge, cleanup, backports): every branch in its own worktree so the main checkout stays on the default branch, and after a merge `worktree_sweep.py list` shows which worktrees are safe to remove (git does the removal). |
| `versioning` | Bumping a version, tagging a release, or writing the changelog and release notes: SemVer, `0.y.z` until a stable release is declared, immutable `vX.Y.Z` tags, Keep a Changelog; runs the README checklist of `plugin-packaging` before a release. |
| `plugin-packaging` | Packaging skills as a plugin for Claude Code, Codex and Antigravity from one repository: layout, manifests, the README standard and checklist, icon, marketplaces, checks. |
| `open-source-review` | Before a repository goes public, and after: license, secrets in tree and history, internal leaks, clean payload, community files, repository settings, identity, data flow, plugin checks. |

### Agents

The two agent definitions in `agents/` apply the skills above in a fresh context. They forbid project edits by instruction; their host deny-list covers `Write`, `Edit` and `NotebookEdit`, not every possible mutation tool. Reviewers can prepare a private draft for an authorized post. Native agent loading and tool restrictions depend on the host; Codex and Antigravity review routes use headless runs. Each answers a different question:

| Agent | Question | Use it when |
| --- | --- | --- |
| `reviewer` | Is the change good? | A pull request or story is ready: it reads changed hunks and their impact set, or identifies coverage supplied by a native review engine, under `review-gate`. |
| `security-reviewer` | Is the change safe? | The change crosses a sensitive boundary: it reads the changed files, then every trust path that reaches them, under `security-review-gate`. |

`ledger.py start` checks the routed install and model before writing. A review start also requires the author and the family assigned by `review_route.py`. `delegate_env.py` requires an unused dispatch id for the routed family and install, and checks the model for every family that takes a model flag. Headless dispatch forms use `delegate_env.py` and `run_env.py` for an environment allowlist and `brief_check.py` to lint the brief; finished logs are scanned locally and read through `log_scan.py show`. Add `--full` for the complete redacted log. HOME remains reachable: protection is environment-only, excluding interactive, desktop-app sessions and in-session subagents; private HOME is deferred. See [run hygiene and its limits](docs/specs/run-hygiene.md).

For multi-unit mechanical batches marked `Batch: mechanical`, `brief_check.py` requires a recorded plan acknowledgment and pilot result with a scale decision before fan-out. The plan, timing, pilot quality and scale decision are advisory (agent judgment). Ordinary handoffs are unchanged.

Delegated briefs tell the run to leave knowledge stores untouched and put decisions and lessons in its report. The host config template gives optional launch flags for supported hosts. [Brief template](skills/handoff/references/brief-template.md), [host recipe](skills/delegate/references/host-template.md#deny-knowledge-tools-at-launch)

Review and rework briefs require `## Proportion`. Rework briefs also need `## Dispositions` and can list up to five immediate fixes by default.

Assign review and planning roles through the matrix in `/setup delegation`. Use `/setup project` for review posting and same-family security fallback, or accept the Default screen that lists them. `review_route.py` chooses the review family before the run, prefers independence and discloses same-family fallbacks; `post_review.py` is the guarded posting path, and posting is marked verified only after observing the expected author and marker. On Claude Code and Codex, SessionStart prints fixed roles, judge and posting words alongside delegation, open dispatch counts and parallel capacity; failures never block startup. Each family posts its own review, and `delegate_env.py` refuses a review run in the shared sandbox that lacks the flags it needs to post. See [roles and posting](docs/specs/agent-roles.md) and [verification receipts](skills/verify/SKILL.md#accepting-someone-elses-work).

When a pull request exists, route with `review_route.py --pr <n> --repo <owner/name>` so the owner can settle scope when a review kind stops converging or reviews hit the rework round cap (`Rework limit`, default 4); `--rounds` shows each kind's round, scope and open earlier findings. [Rework rounds](skills/review-gate/references/rework.md)

Both reviewers cover two rings, the change and its impact set, rather than the whole repository, and report what they traced. A delegate's own test run (`verify`'s `checks.py`, or its self-contained `verify_claim.py`) writes the receipt, and the coordinator reads that output and receipt without running the tests again; ledger acceptance requires a passing receipt for the checkout's current head, or a logged `--accept-unverified --unverified-cause <word> --reason` exception; an ordinary review acceptance records the observed model and any posted review links (`--review-url`). `delegate_env.py` appends an `ended` line with the child's exit code when a run ends, or with the cause when it refused a run that cannot start again; a failed run is closed with a `--cause` word, `ledger.py stale` previews this repository's records that ended or ran long past their budget (`--all-projects` widens the preview, with a warning), a background cleanup started by `ledger.py start`, `finish` and the merge notice removes the worktrees of finished runs whose branch merged, clean and pushed (`ledger.py clean-worktrees` runs it by hand; nothing claimed under a live away lease; `FNL_WORKTREE_CLEAN=manual` or `off`), and on Claude Code a prompt hook reminds a session of its own runs that have no outcome (`FNL_DISPATCH_NUDGE=off`). Outside the version flow, a pull request merges only after every review kind its changed files need has an approving review comment for its current head commit, or for an earlier one that only base merges changing nothing of the pull request follow: a docs review for a docs-only change, code and security reviews for code and instruction files, and a UI review as well for UI files and diagram sources; any other push after a review needs a new review. `skills/review-gate/scripts/merge_check.py` computes those kinds (`--kinds` prints them), runs the merge check, and requires exactly one valid router marker when the base commit adopted the gate; the former low-risk lane is part of the docs kind, and a `lane=yes` marker is refused. A story closes only after verification and every required review passes.

## Supported platforms

The hooks and scripts need Python 3.9 or later.

macOS and Linux are supported. Native Windows is not: the plugin's scripts rely on POSIX file APIs (`pwd`, `fcntl`, `flock`, descriptor-relative opens and `O_NOFOLLOW`), so on Windows a script you run by hand stops with one clear message, while the plugin's hooks stay fail-open and never block a session. Windows users run Claude Code, Codex or Antigravity with the plugin under WSL.

### Supported agents

| Agent | Installs the plugin | Coordinates | Takes delegated work |
| --- | --- | --- | --- |
| Claude Code | Yes | Yes | Code, reviews and advice |
| Codex | Yes | Yes | Code, reviews and advice |
| Antigravity | Yes | Yes | Code and advice through the `agybird` desktop transport first; code, security and UI reviews on `agy -p` with a named model |
| ZCode | No | No | Code, reviews and advice |

Token saver — shortens long tool output so the model reads fewer tokens — is off by default. Run `/setup shorten` to answer its setup questions, or enable it with the one approval in Default setup. `output_cut.enabled` must be true, and `FNL_OUTPUT_CUT=off` takes precedence. Claude Code cuts eligible Bash, Read, WebFetch and MCP text. Codex uses a trusted hook to cut stdout from plain shell commands. Antigravity uses a separately installed hook for `run_command`, with a dry-run preview and backup. It keeps the exit status and any link to the host's full output. It was tried live on all three hosts, headless and interactive. On a recorded sample of four days it kept 43% of large Bash output and 26% of whole-file reads out of the context, before anything is opened again, and cut no rule file and lost no failure line. context-mode 2.2.20 kept out 93% and 98% of the same outputs, but it cut the rule files and lost failure lines in 7 of 300 outputs. Choose by what matters more to you (how it was measured: `docs/specs/output-cut.md`). See [Token saver in Privacy](PRIVACY.md#token-saver).

ZCode, Z.ai's coding agent ([zai-org/ZCode](https://github.com/zai-org/ZCode), Apache-2.0), is a fourth delegate family (12/11/2026). It takes code tasks in its `edit` mode, where it has no shell. See [delegate acceptance](skills/delegate/references/accept.md) for checks it cannot run. It takes advice and reviews in its `plan` mode (reviews since 17/11/2026); it is never run in `yolo`, `guarded` or `build`. A pull request ZCode wrote does not route its reviews yet, and the away lease refuses it. Its facts come from ZCode's own CLI documentation, and a machine's first dispatch starts with ZCode's permission check. `/setup scan` finds it, and a host config without a ZCode row stays valid. A dispatch sends the brief and the code ZCode reads to the model provider set in ZCode's configuration (Z.ai's coding plan by default). See `delegate` `references/agents/zcode.md` "ZCode".

Antigravity takes delegated work through the opt-in desktop transport of [`agybird`](https://github.com/finolabs/agybird) 0.4.8 or later (28/11/2026): on macOS it drives the signed-in Antigravity app through the Accessibility API, one run at a time per machine, with the model the app has set. `agy -p` is used only when the desktop app cannot be (not macOS, the app not running or signed in, Accessibility missing, or blocked too long) or when the work must run a chosen model. Reviews never use the desktop transport: an Antigravity review runs on `agy -p` with the model the router names. A desktop run that is `blocked` (you are using the keyboard, the screen is locked, another run holds the app) has not run yet: it is recorded as `deferred` and retried later, never counted against Antigravity. An Antigravity reviewer posts its own markers with `post_review.py --body-brief` under the `posting` allow-rule, so it never writes outside its workspace. Re-add Antigravity to your helpers in `/setup delegation`, with a preview and your yes. See `delegate` `references/agents/antigravity.md`.

> [!WARNING]
> **Your accounts, your risk.** Delegation, cross-agent reviews, `advisor` second opinions and the quota and context probes start other agents' command-line programs (Codex, Antigravity, ZCode, Claude Code) headless, from scripts, under the accounts you are signed in with, including while you are away under afk. Each provider sets its own terms for that kind of use. A consumer plan may forbid driving its CLI from another agent or a third-party tool, and a provider may suspend an account for it. Read your plan's terms before you turn a family on, prefer an API key or a business plan where its terms require one, and leave a family out of `/setup delegation` if you are unsure. finolabs-vibecode is open source and only starts the agent programs you set up; which agents run, under which account and plan, is your decision and your responsibility.

## Install

Every install path ships the same `skills/` folder. Install the whole plugin on a host, or pick single skills with [skills.sh](https://skills.sh). Choose one way per agent, because both together list every skill twice.

Claude Code and Codex install the plugin from the [FINOLABS catalog](https://github.com/finolabs/plugins), marketplace `finolabs`, which groups the FINOLABS plugins together. This repository also remains its own marketplace (`finolabs-vibecode@finolabs-vibecode`) for existing installs. The catalog selects the installed ref: on both hosts it pins the latest release tag, moved by a catalog pull request after each release. Installs from this repository's own marketplace, or on Antigravity from its address without `/tree/v<version>`, track `main`, the development build with the next `-dev` version between releases. `/update` installs the official release, and only `/update dev` the development build. Releases are the `vX.Y.Z` tags, with notes in `CHANGELOG.md` and on GitHub.

### Claude Code

```text
/plugin marketplace add finolabs/plugins
/plugin install finolabs-vibecode@finolabs
```

From a shell or an agent, run `claude plugin marketplace add finolabs/plugins`, then `claude plugin install finolabs-vibecode@finolabs`. Skills are namespaced, for example `/finolabs-vibecode:handoff`. To try a local checkout for one session: `claude --plugin-dir /path/to/finolabs-vibecode`.

### Codex

```bash
codex plugin marketplace add finolabs/plugins
```

```bash
codex plugin add finolabs-vibecode@finolabs
```

Codex runs a plugin's hooks only after you trust them: open `/hooks` once in a new session. Until then plugin hooks cannot run. Codex 0.167.0 [hooks docs](https://learn.chatgpt.com/docs/hooks) and pinned [vendor source](https://github.com/openai/codex/tree/rust-v0.167.0), researched 07/11/2026, bind trust to normalized event, matcher and handler definitions plus the plugin bundle's file bytes. The bundle fingerprint covers paths and contents, excluding `__pycache__`, `.venv`, `*.pyc` and `*.egg-info`; changing bundled scripts can require renewed trust with unchanged declarations. Check trust after a plugin update. This plugin's live update check and notice remain unverified on Codex.

### Antigravity

```bash
agy plugin install https://github.com/finolabs/vibecode/tree/v0.4.8
```

The following distinguishes shipped support from live delivery; local tests do not prove a host ran a hook.

| Surface | Claude Code | Codex | Antigravity |
| --- | --- | --- | --- |
| Router reminder and startup summary | SessionStart hook | SessionStart hook after trust | Static router rule; no SessionStart summary |
| Usage hooks | Bundled, opt-in | Bundled, opt-in; no skill/agent-use events | Separate previewed user hook, opt-in |
| Context snapshot | Opt-in status-line command; desktop Code-tab delivery unverified | Not covered by this recorder | Opt-in status-line command; no startup Context line |
| Context probe (on request, never a hook) | `/context` on a forked, unsaved copy of the session; live delivery unverified | App-server read of an idle thread; live delivery unverified | Not covered |
| Compaction nudge | No declaration. Background compaction uses PreCompact summary guidance. | One `UserPromptSubmit` handover reminder after hook trust, at the chosen band (85% by default) of the native limit capped at 90% of the context window. | Opt-in compaction stop. |
| PreCompact summary instructions | Stdout feeds summary instructions | Plain stdout does not reach the model | No declaration |
| Merge notice and dispatch nudge | `PostToolUse` line after `gh pr merge`, which can also start the worktree cleaner used by `tidy`; `UserPromptSubmit` line for this session's runs with no outcome | No declaration | No declaration |
| Compaction handover re-injection | Declared on compact SessionStart; live order unverified | Declared on compact SessionStart; live order unverified | No automatic re-injection |
| Auto gate | Opt-in host role gate | Not declared | Not declared |
| Owner quota exception | Silent `UserPromptSubmit` hook with the probe on, in every delegation mode | afk grant under a live lease | afk grant under a live lease |
| Update check / update command | Startup check/notice verified; native `plugin update` help checked | Check/notice unverified; update commands run in an empty profile; recheck hook trust after updates | No automatic check hook; update command run in an empty profile |

See [context snapshot](docs/specs/context-snapshot.md), [compaction delivery](docs/specs/compaction-steward.md#2-re-injection), [quota](docs/specs/quota-on-demand.md) and [update limits](skills/update/references/hosts.md) for the recorded contracts and remaining live checks.

### Single skills, any agent

```bash
npx skills add https://github.com/finolabs/vibecode/tree/v0.4.8
```

The installer lists the skills to choose from; `--skill <name>` takes one directly and `-a <agent>` picks the agent. It copies editable files into your project (or, with `-g`, for every project); to move to a newer release, run the command again with its tag. The plugin path also carries the agents, the session hook and the Antigravity rule, which single-skill installs leave out.

Single-skill installs keep each folder self-contained, with these dependencies: setup’s `scan` subcommand uses the `delegate` tier table (or leaves models unverified without it); for dispatch and advice, `handoff` Dispatch and `advisor` need `delegate` beside them; headless dispatch also needs `handoff`'s brief linter; `handoff` Resume needs `tidy`. Multi-repository handoff needs `tidy`, `delegate` and `afk` for shared coordinator discovery; `status` uses the dispatch ledger when `delegate` is installed and reads kept counts only with usage metrics on. Other skills mention their neighbors by name and work without them. A sensible first pick: `coding-router`, `verify`, `review-gate`, `commit-messages`, plus `setup` to configure them.

### Setup commands

Setup has three commands; on Codex use `$` instead of `/`.

| Command | Does |
| --- | --- |
| `/setup` | Default gives agents the most autonomy that can work here: it shows the settings, features and permissions on one screen and saves them with one yes. Advanced shows a settings table and asks for each permission separately |
| `/setup project` | Default sets release branches, light units and parallel capacity for this repository where supported. Set its concurrent-run total and optional family caps here. Advanced lets you choose full or light unit reviews, test points or tests on request, and the other repository settings. The Git row previews local excludes and config, shared ignore lines to remove and stale pre-push hook repair |
| `/setup doctor` | A check that changes no setting, then one fix per finding with its own approval, including `convert` (move machine settings from `host.md` to `settings.json`) and `rollback`. Git checks ignore rules, the main checkout, merged worktrees, hooks and config |

In Default, one yes covers only the changes on the screen. With a second model family that can review, they include auto-merge into the default branch and the same-family security fallback. Review posting and the afk permissions are listed where they can work. Secrets, spending, publishing a release, version tags, making a repository public and deleting what cannot be recovered still ask you, except that an away session you start with `/afk start` follows its own rules. In Advanced, each permission has its own question, and auto-merge is asked only when you request it. To change one thing, write a sentence after `/setup` ("use Codex for reviews"). The older words still work and open the matching rows or permissions:

| Word | What it opens |
| --- | --- |
| `delegation` | Which helpers take work (keeps detected helpers and saved assignments, and asks what result you want if needed), and the assignment matrix: levels, types of work, models per kind of work, type or level, and effort per dispatch (`models` rules, an Antigravity quota fallback) and roles per agent, plus a fixed `Judge: host` line, written in one pass to `## Assignment matrix` (an extra Claude Code or Codex command, such as `claudealt` or `codexwork`, is a helper of its own); an opt-in load guard on macOS and Linux, an opt-in shared sandbox for delegated runs on macOS (you install `srt` yourself) with separate choices for pushing to GitHub, allowing Claude Code to dispatch selected command-line helpers through the sandbox wrapper without a prompt, and adding an auto mode rule for these launches (guidance to Claude Code, which can still deny one; added only from a protected installed release), and on Claude Code an opt-in heavy-job gate, each with its own question and preview; it also builds `decision-matrix.json` with you (converting an assignment matrix is a `/setup doctor` fix) row group by row group, each write after you approve the edited grid and the preview matches, with a backup and `matrix_setup.py rollback`; host.md stays unchanged |
| `afk` | Set account hosts, hours and guards, manage the local repository registry with a separate yes, or override the two guards for this repository. Tick lease coverage at `/afk start`. Claude Code can add native deny rules for the credential floor. |
| `auto-merge` | Optional authority to merge passing pull requests for your account or one repository, off until your yes here or to a Default screen that lists it; requires independent review and passing checks at the head (hosted checks or, where the repository has none, a passing run of its approved check list, and a local receipt where the repository requires one) |
| `release` | Choose a release branch and local development builds. Both are off by default. Start in the repository to approve its build commands and choose deferred tests or hosted CI (off by default). With deferred tests unset and no batch receipt, the usual checks apply. Explicit `on` needs a batch receipt or an eligible substitute. An ordinary check with no batch receipt can use a matching approved `checks.py run` receipt with local receipts enabled. `verify`'s checkpoint tests still apply. Ask for user scope to set defaults across repositories. |
| `verify` | A repository's check list, read from its scripts and manifests without running them, saved in its own folder. With Check lists on, agents save it and add to it without asking, and removing or changing a command still asks you. Each check is marked light or heavy, with optional per-head local receipts, a pre-push hook and a cheaper CI workflow |
| `project` | Per-repository ledger and task-file settings in the repository's settings file, and Git setup |
| `git` | Preview local excludes and config, shared ignore-line removals and stale pre-push hook repair |
| `quota` | The opt-in quota probe, a routing threshold (5% by default), and optional per-install weekly floors |
| `metrics` | Usage-metrics consent and retention, and the separately approved Antigravity usage hook |
| `compaction` | The native compaction threshold (on Claude Code also for one repository or one model, with a launch line for a coordinator's own value), context snapshots and the opt-in Antigravity compaction stop |
| `companions` | Companion skills, with install commands shown only on request |

### First check

Run `/setup doctor` for a report that changes no setting. Then ask your agent: "Route this change through the coding router and tell me the depth you chose." It should load `coding-router`. After the task, ask which checks ran, what they showed and what remains unverified. On Codex, complete `$setup instructions` before this first task.

## Getting started in detail

The short version is "Start here" above; the order is `/finolabs-vibecode:help`, `/setup`, a first real task, then `/setup instructions` (right after setup on Codex) and `/finolabs-vibecode:status`.

1. **Install** for your host (above), then open a new session: plugins load when a session starts.
2. **Type `/finolabs-vibecode:help`** (`$help` on Codex). It explains where to begin. It answers in plain words and gives one next step. Ask for developer detail when you need it.
3. **Run setup once**: `/setup` (Claude Code, Antigravity) or `$setup` (Codex), then `/setup project` in a repository. Each offers “Default (recommended)” first. It shows the exact changes on one screen and saves them after one yes. It lists each new assignment, or says that current routing is kept. Advanced shows a settings table and asks for each permission separately. Setup calls out unavailable settings and shows install commands for missing companions. Setup installs nothing. Usage recording needs its own consent. On Codex, type `$setup instructions` next so your instructions point coding work at the router from the first task.
4. **Give it a first real task.** Ask for a change; the agent starts coding work by loading `coding-router`. It chooses a workflow and depth (MIN, NORMAL or DEEP), checks the result, and explains what happened in your register within the same chat. On Claude Code and Codex a session-start reminder prompts the router (Codex hooks need your trust) and on Antigravity an always-on rule does; setting Routing to off removes the Claude Code/Codex reminder, while Antigravity's static rule stays.
5. **What you should see:** a stated depth and reason, expressed in everyday words for a beginner; commits written as `commit-messages` says; pull requests held for the posted reviews their files need (one docs review when only documentation changed); sensitive boundaries add the full security procedure; and, if delegation is set up, bounded tasks whose results are checked before acceptance.
6. **After your first result**, type `/setup instructions` to set how your assistants work with you (already done after setup on Codex). Ask about repository progress or type `/finolabs-vibecode:status` for a report in chat. Return to `/finolabs-vibecode:help` whenever you need help with a skill.
7. **Go further** when you need it: [Host configuration](#host-configuration) for delegation, [Usage metrics](#usage-metrics) for what is recorded and where, and [Works well with](#works-well-with) for companion skills.

Companion lines never install anything: setup prints a checked command and records nothing. Setup's [`companions` feature](skills/setup/references/features/companions.md) uses the [checked companion table](skills/setup/references/companions.md), including markmap for mind maps and outlines. `typesafe-ai` is an optional companion for your own projects; the plugin's judge is the small host model and the skill is no part of it.

## Works well with

These skills set the gates and the routing; they do not try to replace good phase tools. They pair with [Matt Pocock's skills](https://github.com/mattpocock/skills) (MIT): `tdd` and `diagnosing-bugs` inside the work `coding-router` routes, `code-review` as the reviewer's instrument in the review gate, `grilling` and `prototype` for clarification (`shape` runs first; `grilling` when `shape` is missing or you ask for it), `pr` for pull request bodies, and `handoff` for portable handovers. Install that pack with its own instructions; `/finolabs-vibecode:help` points to its skills when they fit. The two packs are independent projects.

For reviews, the gates and the `reviewer` agent use each host's native instruments: `/code-review`, `/security-review` and `claude ultrareview` on Claude Code, `codex review` on Codex. Antigravity has no native review command, so it reviews by reading the diff on `agy -p` with the model the router names, and the native second pass runs on Claude Code or Codex. For security audits, the security gates recommend [Cloudflare's `security-audit` skill](https://github.com/cloudflare/security-audit-skill) (MIT):

```bash
npx skills add https://github.com/cloudflare/security-audit-skill --skill security-audit
```

For interface reviews, `ui-review-gate` holds its own WCAG 2.2 AA criteria list and measurement snippets, and uses two companions only when you have installed them (it never installs one): [`shadcn`](https://github.com/shadcn-ui/ui) (MIT, by shadcn/ui; `npx skills add shadcn/ui --skill shadcn`) for requested fixes in a repository with a `components.json`, whose CLI may reach the shadcn registry, and [`frontend-design`](https://github.com/anthropics/skills) (Apache-2.0, by Anthropic; `npx skills add anthropics/skills --skill frontend-design`) for the requested redesign step of a design audit. The [Web Interface Guidelines](https://github.com/vercel-labs/web-interface-guidelines) (MIT, by Vercel Labs) may be read as a reference on request.

The visual review criteria draw on [hallmark](https://github.com/nutlope/hallmark/tree/04977e15f3dfd6ee4b74c887dac3eb52665d6c92) by the Hallmark contributors (MIT, pinned at `04977e1`). This is a source credit, not a dependency or install step. The [license notice](skills/ui-review-gate/references/LICENSE-hallmark.txt) ships with the skill.

`setup` lists missing companions in its table, each where it fits: [`agybird`](https://github.com/finolabs/agybird) (MIT), which runs Antigravity dispatches for `delegate`, through the Antigravity desktop app first, when Antigravity is a delegate or reviewer of Claude Code or Codex, and [`vietnamizer`](https://github.com/finolabs/vietnamizer) (MIT), which writes and edits Vietnamese documents for people. The setup companion table uses pinned single-skill install commands; plugin installs from the `finolabs` catalog are an alternative, and users should choose one path per host. For diagrams in docs, the README or a deck, it also suggests [`diagram-design`](https://github.com/cathrynlavery/diagram-design) (MIT, by Cathryn Lavery), which draws them as self-contained HTML or SVG with PNG export; it sends nothing to its author, and a generated file loads its fonts from Google Fonts when opened. For mind maps and outlines it offers [`markmap`](https://github.com/finolabs/markmap-skills); optional [`typesafe-ai`](https://github.com/typesafe-ai/skills) supplies judgment cookbooks. Use the [checked companion table](skills/setup/references/companions.md) for install commands, dates, data costs and fallbacks.

## Privacy

The plugin has no server. On its own it makes one network call, the update check (a GET to GitHub's latest-release endpoint that sends nothing about you; `FNL_UPDATE_CHECK=off` stops it). The judge makes no call: the small model of your host answers. Usage metrics stay off until you consent and never leave your machine. The optional quota and context probes run your own agent programs, which reach their providers with your own accounts; the plugin sends nothing itself. Delegated work goes to the agent you choose, under its provider's terms. [PRIVACY.md](PRIVACY.md) lists every file, field and switch.

On Claude Code, if the desktop title tool refuses a rename, the agent can queue its chosen title for its session’s next prompt. The title can replace one you set. Use `FNL_SESSION_TITLE=off` to disable the [session title hook](docs/specs/session-title-hook.md).

## Usage metrics

Off until you say yes in `/setup metrics`, where you also pick how long events are kept: 30, 90 or 365 days. Hooks then record metadata about your own sessions on your machine: a time, a session id, a short code derived from the repository path, the name of one of the plugin's skills or agents that ran, the router's depth, a review verdict, and the number of tasks a coordinator kept with a fixed reason and who settled it, plus task identifiers, delegated run identifiers and judge receipt site, grader, result and followed status. With the same consent, the plugin's own scripts record merge-check outcomes (fixed block reasons and review kinds, capped rework rounds and the pull request number), merges (the number and whether they were automatic) and heavy jobs (outcome, wait, run time and queue length). They never record prompts, code, command text, file paths or review text, and metrics send nothing anywhere ([PRIVACY.md](PRIVACY.md)).

| Host | What is recorded |
| --- | --- |
| Claude Code | sessions, skill and agent use, first edits, commits, review comments, the router's depth, keep/task/judge receipts and dispatch identifiers |
| Codex | the same without skill and agent use; trust the hooks once with `/hooks` |
| Antigravity | the same as Codex; its hook is not part of the plugin, and setup adds it to your own `~/.gemini/config/hooks.json` only after a clear yes (`usage.py antigravity-hook`, with a backup; `--remove` takes it out) |
| Every host | merge-check outcomes, merges and heavy jobs, written by `merge_check.py`, `auto_merge.py` and `heavy_run.py` themselves, not by a hook; they stay out of the session counts |

Hook and command events are best effort. Dispatch effort and available quota snapshots are local ledger fields. Stop recording with `FNL_METRICS=off` or ask `status` to withdraw consent; it asks you first, then runs `usage.py consent --revoke --yes`. Delete recorded data with `status purge`.

## Update check

On by default, independently of usage metrics consent. The check and startup notice are verified on Claude Code and unverified on Codex and Antigravity; Codex ships a hook, while Antigravity has no automatic update hook. A startup hook reads a local cache and starts a detached worker when it is missing or at least 24 hours old. The update worker makes one network call: one HTTPS GET to `https://api.github.com/repos/finolabs/vibecode/releases/latest` with generic User-Agent `finolabs-vibecode-update-check`. It sends nothing about the user, repository, session or installed version. GitHub sees the connection's source IP. Only a timestamp and validated stable release tag are cached; no response text is displayed. Failures stay silent and the session continues.

A newer stable version prompts the agent to let the user know they can type `/update` (on Codex `$update`), at most once per session. That skill shows the installed and cached available versions, asks for a clear yes before a native update, and records “skip this version” or “never ask” when requested. Claude Code needs a restart after updating; Codex hooks may require renewed trust through `/hooks`, including after bundled script changes (0.167.0 vendor source, 07/11/2026). On Codex the update is a catalog upgrade and `codex plugin add`, which replaces the installed copy (verified in an empty profile on 2026-12-04), then trust its hooks again; the Antigravity one (an install from the release tag replaces the old copy) was verified in an empty profile on 2026-12-04. After an update, `/update` walks a checklist of what the new version adds; `/update whats-new` only shows it. The first carrying stable release gives no notice of itself. Set `FNL_UPDATE_CHECK=off` to stop requests and notices; “never ask” suppresses notices only. Antigravity has the skill but no automatic update hook. See [PRIVACY.md](PRIVACY.md) and the [spec](docs/specs/update-check.md).

## Where the plugin keeps its files

The data root defaults to `~/.finolabs/vibecode/`, using the account home from the operating system. Only `setup` changes it.

| Path under the data root | Holds |
| --- | --- |
| `settings.json` | machine settings and opt-ins once you convert through `/setup` (delegation mode, agents, reach, reviews, quota probe, heavy-job limits, sandbox, afk, compaction and the rest), with backups under `state/settings/backups/`; a repository's `.finolabs/vibecode/settings.json` is a different file |
| `repositories.json` | Shared registry of local checkouts and coordinators for afk and handoff. Handover saves and takeovers can register a first coordinator. Use the verified replacement's session ID to update an existing entry. Select lease coverage at `/afk start`. |
| `host.md` | prose for the host agent (machine rules, briefs folder, command forms); until you convert it also holds the machine settings and opt-ins |
| `decision-matrix.json` | the decision matrix: which install, model and effort take each kind of work and level; written only by `/setup delegation` after a preview, with up to five `decision-matrix.json.bak-*` backups |
| `ledger.jsonl` | dispatch ledger |
| `state/` | consent and usage events; update, auto-gate and quota state; private handovers, context snapshots, verification receipts, review drafts and setup previews (see [retention and purge boundaries](PRIVACY.md)) |
| `logs/`, `bin/` | plugin logs and helpers |
| `tmp/` | private transient files |

In setup's **Data location** step, keep the default (recommended) or name an absolute local folder outside every git work tree. Setup previews the regular files to copy and a digest binding their contents and the target. After a separate clear yes, the agent passes the full preview digest to the writer, which copies into an empty folder, with folders mode `0700` and files mode `0600`, then publishes the pointer atomically. It skips symlinks, special files and `tmp/`, leaves the old folder untouched, and asks you to remove it yourself when ready. Check and the agent scan report the effective root and its source.

The fixed anchor `~/.finolabs/vibecode/root.json` contains the new absolute `root` and a random `id` matching the new folder's `.root-id`. A present but invalid pointer turns consent-bearing reads off; the default's old opt-ins cannot reactivate them. The root, pointer and each opened component must pass ownership and no-follow checks; relocated roots and their ancestors cannot be group- or world-writable. Network file systems and Windows are unverified and unsupported for relocation.

A home folder that other users can write to lets them swap folders under it, so keep your home folder private.

`HOME`, `XDG_*`, `FNL_STATE_DIR` and `ORCHESTRATION_HOST_CONFIG` cannot redirect consent, opt-ins, auto gate or quota files. The absolute `FNL_STATE_DIR` override and the older `${XDG_STATE_HOME:-~/.local/state}/finolabs-vibecode` folder remain compatibility paths only for usage events; the older folder is used only before relocation, while the default state folder is absent. Metrics atomic-write temporary files stay beside their destination, including on these compatibility paths. `ORCHESTRATION_HOST_CONFIG` still selects non-consent settings such as Delegation mode. The ledger no longer follows environment overrides. Each host's own configuration and project-local `.finolabs/` briefs/logs stay in their existing locations.

## Host configuration

Optional quota probing is off by default and independent of metrics. In `/setup quota`, approve the programs and account folders to probe. Every routing and dispatch command then asks the programs of the installs it considers, side by side, and takes quota from those replies alone. No quota reading is stored for a later command. A failed reading is tried once more; then the install is left out of routing and refused at dispatch, and the next command asks again. Add missing installs in `/setup quota`. The routing threshold defaults to 5%. Optional per-install weekly floors override it for weekly pools. Among equally eligible installs of a family, routing prefers a 5-hour window that meets the threshold over a reading without one. Claude weekly-only readings leave 5-hour availability unknown. Scan and Check show the labels, times and pools. The programs contact their providers, and `FNL_QUOTA_PROBE=off` disables the probe. See [privacy](PRIVACY.md#quota-probe).

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/settings-scopes-dark.png">
    <img src="assets/settings-scopes-light.png" alt="/setup covers user scope, /setup project covers the current repository, and /setup doctor diagnoses and offers fixes. Default previews the exact changes and asks once, including instruction-check consent when listed. Advanced shows a settings table and asks separately for grants. User scope holds settings.json for machine options and defaults on a converted install, including away guards, apps, lease hours, the release branch, development builds and the grouped or full unit-review default; before conversion the machine options are read from host.md, and the release defaults need conversion. It also holds decision-matrix.json, host.md with its prose and legacy assignment, and approved digests, written after your yes or by Check lists. Project scope holds checks.json, dev-build.json with approved commands, and settings.json for ledger, tasks, parallel limits and caps, auto-merge, deferred tests, hosted CI, release branch, development builds, an optional decision-matrix override and the two away guards. A project can override unit review and save the release scale together with the review stance under one settings approval. Outside the approved settings file, the project Git row previews local config and excludes, selected shared ignore removals and applicable hook repair. Default includes Git in the project screen. Advanced and doctor ask separately for each Git change. /setup shorten opens Token saver. /setup compaction proposes Claude Code autoCompactWindow and requires separate approval before writing. Default lists review posting on its one screen; Advanced asks separately per family. Project setup can preview a Claude Code companion import for its own approval. Project files count while their bytes match the approved digests; a digest binds the list or settings file, not the code its commands run." width="920">
  </picture>
</p>

Project progress uses per-repository ledger and task-file settings confirmed in `/setup project`, while `/setup instructions` writes the project work convention and dated Outcome anchors. These settings and the parallel limit live in each repository's own settings file, `.finolabs/vibecode/settings.json` in the main checkout (kept out of git through `.git/info/exclude`, and read only while it matches the digest approved in the data root). Since 0.2.5 the `## Project settings` and `## Project labels` sections and the global `Ledger project:` and `Task file:` lines of `host.md` are no longer read: set them again per repository, then delete them by hand.

Parallel capacity is user-set, advisory and shared across coordinators; [slot checks](docs/specs/parallel-instances.md) do not reserve capacity.

The orchestration skills keep machine facts that scripts read (agents on this machine, reachable delegates, review limits, quota probe, heavy-job limits, sandbox, afk choices and the opt-ins) in the data root's `settings.json` once you convert through `/setup`, and in `host.md` until then; `host.md` keeps prose only (command forms, allowed models, allow-rules, machine rules). `/setup` offers the conversion once, after a preview and a backup, `/setup convert` runs it on request (after an upgrade to 0.4.0, `/update` offers it), and `/setup doctor` reports where each area is read from. Every limit a script reads converts, the review brief's `Review test modules` and `PR size limit` and the light-slot and unit-test memory limits included; only the ZCode executable path stays in `host.md`. Update the plugin on every host first: an older plugin finds no moved section and reads every opt-in as off. After conversion change these settings through `/setup`; an old section written back into `host.md` changes nothing and doctor reports it as stale. The parallel limit is a per-project setting in that repository's approved settings file, `.finolabs/vibecode/settings.json` of the main checkout. Start from `skills/delegate/references/host-template.md`, which holds prose sections only. File-backed opt-ins and Routing come from the canonical settings; `FNL_ROUTING` can override Routing, and opt-in environment switches can disable collection; `ORCHESTRATION_HOST_CONFIG` applies only to non-consent settings. Put the data root where every coordinator's sandbox can read and write it, using setup's relocation step when needed.

The judge is the small host model; `judge.py` screens each question and checks the answer and makes no network call. Jev (TypeSafe) was retired on 26/11/2026: setup no longer asks for a judge, a `Judge: jev` line in `## Assignment matrix` reads as the host model, and `TYPESAFE_API_KEY` is no longer read. The optional `typesafe-ai` skill is a companion for your own projects, outside the plugin. The judge informs bounded semantic decisions and grants no acceptance or authority.

## Layout

```text
.claude-plugin/plugin.json        Claude Code manifest (the version's single source of truth)
.claude-plugin/hooks.json         Claude Code hooks: the session reminder, the update notice, usage metrics, the dispatch nudge, the session title hook, the merge notice, the proof reminder, the PreCompact summary instructions, the opt-in auto gate, the run-name gate, the away question gate, the afk stop and permission hooks (the opt-in heavy-job gate is not in this file: `setup` writes it into your own Claude Code settings)
.claude-plugin/marketplace.json   Claude Code marketplace listing this repository
.codex-plugin/plugin.json         Codex manifest, version kept equal
.codex-plugin/hooks.json          Codex hooks for the session reminder, update notices, usage metrics, the compaction nudge, PreCompact and opt-in Token saver cutting of shell output (named by the manifest)
.antigravity-plugin/plugin.json   Antigravity manifest, version kept equal
.agents/plugins/marketplace.json  Codex marketplace listing this repository
.github/readme-standard.json      this repository's README headings and house style for plugin-packaging's readme_check.py
agents/*.md                       code reviewer and security reviewer definitions (no project edits; authorized posting uses a private draft)
agents/openai.yaml                Codex skill-list display metadata
skills/*/SKILL.md                 self-contained skills, model-invoked or flagged user-only on Claude Code
skills/advisor/references/committee.md       committee procedure, loaded only for a committee
skills/advisor/references/choose.md          choose mode: one option or none during an away lease
skills/afk/references/decide.md              the away decision ladder, its two checks and the record of each attempt
skills/afk/references/rules.md               the afk rule table generated by afk.py rules
skills/delegate/references/coordinator-sessions.md  spec coordinator and task sessions
skills/plugin-packaging/references/readme.md README standard and checklist that every release walks
skills/help/references/map.md                every skill, agent, script and setup feature; a test fails when a script or feature is missing
skills/tidy/references/knowledge.md          remember/recall procedure; handovers live in references/handover.md
rules/AGENTS.md                   session-start reminder: an always-on rule on Antigravity, printed by scripts/session_start.py on Claude Code and Codex
assets/                           icons, light/dark renderings of the diagrams, archived screenshots and their NOTICE
evals/                            trigger, behavior and parity cases for `claude plugin eval`
scripts/                          repository/shared helpers and checks: routing, reviews, receipts, judge, context, hygiene, slots, quota, metrics and setup; shared helpers have byte-identical copies in consuming skills
skills/*/scripts/                 self-contained copies plus skill-only helpers; the full inventory is in help/references/map.md
docs/specs/                       design specs (index.md) and one-file work records; work-tracking.md defines their contract
docs/diagrams/                    HTML sources of the architecture, task-lifecycle, request-to-merge, host versus vibecode, delegation sequence, away decision sequence, afk mechanism, session health, settings scopes and assignment matrix diagrams
docs/how-it-compares.md           how the plugin relates to the hosts' own subagents, agent teams, /loop, /goal and scheduled runs
tests/                            unit tests for the repository scripts, the ledger, the metrics hook and the status report
CHANGELOG.md                      Keep a Changelog
LICENSE                           MIT
```

## Validate

```bash
claude plugin validate . --profile directory
```

```bash
agy plugin validate . --strict
```

```bash
claude plugin eval . --tag trigger --ablation none
```

```bash
claude plugin eval . --tag quality --ablation none --scaffold
```

The trigger cases check that each skill fires on a representative prompt and that unrelated prompts load none; the quality cases grade what a skill makes the agent decide. The `behavior` cases, a subset of `quality`, are the ones to rerun after changing a skill's rules. The repository root `CLAUDE.md` is context for agents working on this repository; the validator warns that a plugin does not load it, which is intended.

## For engineers

One engineering practice for AI coding agents, packaged as a single plugin with a focused skill set. It tells an agent how to route a change, how deep to go, how to delegate to other agents and accept their work, how to commit, version and release, and which review and verification gates a change must pass.

The [0.2.0 changes](CHANGELOG.md#020---2026-11-08) include [review roles, the navigator and verification receipts](docs/specs/agent-roles.md), [setup modes and companions](docs/specs/setup-restructure.md), [run hygiene](docs/specs/run-hygiene.md), [work records](docs/specs/work-tracking.md), [quota on demand](docs/specs/quota-on-demand.md) and [parallel slots](docs/specs/parallel-instances.md). [`route_task.py`](scripts/route_task.py) prints the budget and run form for the tier and effort of the first candidate the resolver (`decision_matrix.py resolve` or `route_pick.py pick`) printed; the resolver alone decides models, efforts and order.

Release 0.4.8 ([release record](docs/specs/release-0.4.8.md)):

- **Live quota.** With the quota probe on, routing and dispatch read quota live for each install they consider, and no stored quota reading decides. An install with a recent login or sandbox block can be skipped before any reading. Session start shows no quota number; `/setup doctor` reads it live.
- **Check lists without the extra step.** With Check lists on in `/setup` (off until you turn it on), agents can save a repository's test commands and add new ones without asking. Each new command must be declared in the main checkout exactly as in the default branch last fetched from `origin`, and the commands already approved stay as they are. When the automatic save refuses, for example for a list tracked by Git, an edited or deleted approved list, or a removed or changed command, agents ask you. An approved list runs the checked-out code on your machine, so [run it only for code you trust](skills/verify/references/checks.md).
- **Fewer test runs, merges without hosted CI.** A delegated task runs the tests its brief names. With auto-merge on, a pull request into the default branch of a repository without hosted checks can, when no hosted check is reported or due, use a passing run of its approved check list as its test proof; reviews and the other merge gates still apply.
- **Auto mode rule.** `/setup` can add one rule so Claude Code's auto mode may start delegated runs through the plugin's wrapper, with the shared sandbox on. A launch can still be denied; close sessions on an older release before you add it. Its scope and removal: [auto mode rule](docs/specs/claude-dispatch-rule.md).
- **Try before asking.** Agents are told to do setup, runs and tests themselves or delegate them. This is a rule agents follow, not a lock.
- **UI reviews that judge the whole screen.** `ui-review-gate` judges the whole screen before any element and asks what to trim and what must stay readable. Reviewers judge; no number decides.

Release 0.4.7 ([release record](docs/specs/release-0.4.7.md)):

- **Away mode authority.** `/afk start` gives each repository you tick full authority by default and asks only what to forbid there. Agents take the next backlog item when their list ends. Repository instructions and the host's own rules still apply to merges, deploys and tags there.
- **Publishing while away.** A package, public release or post, or a tag or deploy that causes one, waits for your yes recorded in the lease. This is a rule agents follow, not a lock. Run `/setup afk` again to refresh an `AGENTS.afk.md` overlay you approved earlier.
- **Next-step box while away.** During a lease on Claude Code, the question hook also denies the desktop app's next-step box when it carries a question or answer buttons; a recap alone passes. The box still appears if the hook is off or fails.
- **Review posting.** A reviewer that cannot write files can pass its report straight to the posting command.

Release 0.4.6 ([release record](docs/specs/release-0.4.6.md)):

- **Claude Code login recovery.** A wrapped run can renew an expired login and retry once in the same checkout within the remaining time and budget. The quota probe can also try one short renewal call and read again after an unreadable Claude reply.
- **Claude quota resets.** The probe reads reset dates that include a year. This fixes `quota unread` when a weekly reset falls in the next year.
- **Reviews.** With the quota probe on, routing skips reviewers without a fresh reading. At GitHub's 300-file comparison cap, the gate and brief use an exact local diff or a verified paginated file list. Review briefs give the posting command and a checkout command for large patches. If posting refuses a draft for missing or extra finding IDs, the message names them.
- **Session titles and doctor.** After a Claude Code desktop title-tool refusal, the agent can queue a title for the next prompt. Set `FNL_SESSION_TITLE=off` to disable the hook. Doctor explains when to refresh versioned sandbox paths.
- **Verification.** The test selector lists direct tests first. Approved checks can report matching failures already present on the pull request base.
- **Run refusals.** A run inside another `heavy_run.py` exits 78 before queuing. Call the inner command directly. If a launch says the run-log folder is open to others, run `chmod 700` on that folder and retry.
- **Away mode.** When a covered repository names a coordinator, the stop hook applies only to that session.

Release 0.4.5 ([release record](docs/specs/release-0.4.5.md)):

- **Light tests beside the last heavy job.** Light test runs can start beside the only running heavy job of another repository, whichever of the two heavy locks it holds. A light run that gives no time stops after 15 minutes. See [machine-wide slots](docs/specs/heavy-memory-slots.md).
- **Auto-merge for the release pull request.** Where you turned auto-merge on, it also merges the release pull request once the merge check passes. The tag and the publication still wait for you.
- **Smaller fixes.** Codex quota is not read from session files that a running delegated run could write. Shortened output masks a session id stored under a sensitive name. The local merge check follows a link between `AGENTS.md` and `CLAUDE.md`.

Release 0.4.4 ([release record](docs/specs/release-0.4.4.md)):

- **Version reviews.** The gate, router and brief use the whole version to determine review kinds. A qualifying earlier code approval can cover reviewed commits and leave only the fix for the next code review.
- **Sandbox and setup.** The shared sandbox accepts the protected macOS search path and a Codex configuration shared with another recorded install. Setup can update instructions for more recorded installs, and the doctor checks whether the auto gate loads on the hook launcher's Python.
- **Delegation and verification.** Dispatch refusals name the cause. Routing respects quota exhaustion even when a run can be accepted. Verification reports waits and tests that hit its time limit.
- **Machine-wide slots.** A second heavy job can run from another repository after 60 seconds if at least 12 GB is free, or the configured minimum if higher. Light test runs can start beside one heavy job on the same conditions. A run that asks for more than 15 minutes counts as a heavy job. A local gateway install has one open dispatch across projects. See [machine-wide slots](docs/specs/heavy-memory-slots.md) for the current rules.
- **Machine limits.** Heavy-job load limits and light slots default to values based on the logical CPU count. Saved limits still take precedence.
- **Default setup.** One yes also covers auto-merge, review posting, the same-family security fallback and the afk permissions, each listed with its condition and how to turn it off. An upgrade turns none of them on.
- **Run names and reasons.** Delegated run names start with a shape for the model. Closing a run as failed, or accepting it without a receipt, records why.
- **Owner exceptions in the hosted check.** With `.github/merge-check-owner` on the default branch, the hosted `merge-check` status can count an exception from that account. You still merge by hand.
- **Models and quota.** The default decision matrix follows the current Codex and Antigravity models, and saved choices stay. Codex quota is read from its recent session files first.
- **Diagram reviews.** Diagram HTML needs code, security and UI reviews unless the repository declares `Diagram sources: static`.

Release 0.4.3 ([release record](docs/specs/release-0.4.3.md)):

- **Claude Code models.** The defaults are Opus and Sonnet 5.6. Saved matrices keep their model selections. Run `/setup scan` and then `/setup delegation` to switch.
- **Delegation.** Wrapped Claude Code runs check that the install works inside the shared sandbox before launch. After a login error, Claude Code gets one chance to renew its login outside the sandbox. Routing skips recently blocked installs and moves only no-limits gateways behind installs with fresh usable quota.
- **Reviews.** Each reviewer family posts its own review; nobody posts one for another family, and a relayed comment counts for no review kind. A review run in the shared sandbox that lacks a flag it needs to post is refused before it starts.
- **Run evidence.** The ledger confirms recorded finishes even when a log scan has warnings. Log commands use the same run-log folders, and verification refusals name the cause.
- **Release checks.** The release pull request’s `checks` job runs [`drift_check.py`](scripts/drift_check.py). The release record needs one row per fixed product surface, diagram across both themes, and help page for each skill changed since the previous tag. See the [release drift check spec](docs/specs/release-drift-check.md) for the row format.

Release 0.4.2 ([release record](docs/specs/release-0.4.2.md)):

- **Compaction.** Claude Code compacts in the background with PreCompact summary guidance. Use `/setup compaction` to preview `autoCompactWindow`. Codex gives one handover reminder before automatic compaction.
- **Routing and review.** Prefer installs with fresh usable quota over no-limits gateways in the same row. Skip Antigravity models absent from a fresh CLI offer. Version code review can run in parts. An independent host subagent can review when regular independent routes are unavailable.
- **Setup and delegation.** Open Token saver with `/setup shorten`. Settings readers ignore unknown keys. The Claude Code start gate accounts for literal Git `-C` paths. Shared-sandbox runs leave project settings edits and worktree creation to the coordinator or an authorized run outside that sandbox.

Release 0.4.1 ([release record](docs/specs/release-0.4.1.md)):

- **Simpler setup.** `/setup` and `/setup project` offer Default with one screen of exact changes and one approval, or Advanced with a settings table and a separate question for each permission. The project Git row previews excludes, config, shared ignore removals and stale hook repair. `/setup doctor` checks Git and offers fixes individually. `/setup roles` now opens delegation. Doctor offers assignment-matrix conversion. Project instructions can add a separately approved Claude companion.
- **Grouped release units.** Grouped units merge into the release branch on a clean merge and a passing build or syntax check. Writers test their changes once while building. On the owner's request, `Unit review level: Large` brings reviews due by content forward. When all units land, run the full suite including end-to-end tests, then one code and security review pass. After any fixes, run the full suite again at the final head before `main`. Full units keep reviews by content. The release pull request merges on your approval, or under auto-merge when you turned it on.
- **Release scale.** Set an optional scale in `/setup project` and confirm it on each new release branch in `/setup release`. The five scale lines cover users and load, stage, failure cost, the simplest sufficient design and when to revisit it. The three review stance lines cover supported environments, actors the product defends against and accepted risks. Plans and briefs carry the scale and stance from approved project settings or applicable instructions. `release_stage.py` flags oversized or growing units, excessive test plans, more units than planned and overlapping small pull requests. Its `over:` advisories never block.
- **Release stage and test list.** `release_stage.py` reports what comes next. It uses the open release pull request's head or, before that pull request opens, the hosted release branch head. Claude Code and Codex show the saved stage at session start and after compaction, and Claude Code reminds you after a merge and at the release branch's test stage. Review briefs name the stage and scope fix reviews to the fix. `select_tests.py --all` lists the full suite, and a full `heavy_run.py run --batch` on a different branch prints an advisory. In this repository, unit pull requests into `dev/v*` run the light CI checks. Other pull requests and pushes to `main` run the test shards. [Version flow](docs/specs/version-flow.md)
- **Opt-in Token saver.** Run `/setup shorten` to turn it on and use `output.py find` to reopen saved details. Routing also skips installs or Antigravity model pools with a recorded quota failure until they can run again.
- **Owner quota exception.** On Claude Code with the quota probe on, type `/delegate` to allow a named install below its quota threshold for that turn. A covered afk decision can allow one run. See the [quota exception](docs/specs/owner-quota-exception.md).
- **Quota-aware routing.** The default threshold is 5%, with per-install floors for weekly pools. Among equals, a fresh 5-hour window that meets the threshold takes precedence over a fresh reading with no 5-hour window. Reviews use a usable family outside the author's families first.
- **Safer coordinator handover.** One repository or `/handoff all` uses the same advisory stop procedure. Each outgoing coordinator settles the runs and sessions it started for the repository and records whether it is safe to take over.

Release 0.4.0 ([release record](docs/specs/release-0.4.0.md)):

- **Opt-in auto gate on Bash.** This release added recognition of Bash branch and worktree starts under Delegation mode `auto`. File tools and Bash shared its eight-hour repository window. See [Bricks, not a framework](#bricks-not-a-framework) for the current per-branch gate.
- **One branch for a version, one build in use.** Opt in through `/setup release` or user setup. Units land on `dev/vX.Y.Z` before one release pull request. On your own machine the agent can apply each green landing with your approved commands (advisory, agent judgment). `/status` shows the recorded build. Turning `dev-build` off blocks `apply`. The approved `dev_build.py return` still restores the stable build. [Release flow](docs/specs/release-flow.md)
- **Breaking: removed and renamed skills.** The names `ask`, `brb`, `gtg` and `session-hygiene` were removed in 0.4.0 (type `help`, `afk` and `tidy`), as were the pause and restore point skills; the navigator agent is now `/advisor goal`, and `checks` is renamed `verify` (`/setup checks` is now `/setup verify`). None keeps an alias. `/setup doctor` flags retired names and gaps in other local Claude Code and Codex installs with the plugin. Use `/setup instructions` to review and repair those files.
- **Repository progress in chat.** Ask about progress or run `/status` to see per-feature task counts, what unfinished work waits on, open pull requests and open delegated runs. The local usage dashboard is removed. The report writes nothing. Its seven-day implementation dispatch count comes from the ledger, and the kept count requires usage metrics. `FNL_PROGRESS=off` stops it reading task files.
- **One decision matrix.** Every choice of helper, model and effort comes from one resolver. `/setup delegation` converts your assignment matrix into `decision-matrix.json`, or builds one with you after a preview. Until then, routing reads an existing assignment matrix. Cells without an explicit selection can inherit the [built-in model and effort defaults](skills/delegate/references/models.md). `ledger.py start` refuses a dispatch the resolver did not route.
- **Updated Codex defaults.** See the [model catalog](skills/delegate/references/models.md) for the new level 5 default. The previous model still works in saved matrices. `/setup scan` proposes catalog IDs for confirmation and keeps confirmed lists unless you ask to refresh them.
- **Machine settings move to `settings.json`.** `/setup convert` (offered once by `/setup` and by `/update`) moves the sections scripts read out of `host.md`, after a preview and a backup. Update the plugin on every host first.
- **Reviews count the model that ran.** A review counts for the family and model its run reported (`ledger.py finish --actual-model`), one review pass may post several kinds, a later round reviews only what changed and rules on each earlier blocker, and a stalled review stops for you.
- **Tests run once per layer.** A delegated run is a worker: its own test run writes the receipt and the coordinator does not rerun it. `heavy_run.py run --batch` runs independent test modules in available light slots, keeps dependent modules in one runner with `--together a,b`, and summarizes failures against a cached baseline. Heavy batches run serially; `/setup release` chooses deferred tests per repository. With `deferred-tests` absent and no batch receipt at the head, the usual check rule applies.
- **Check planned work before calling it done.** Agents ask `/advisor goal` which planned items are met, missing or deferred before closing a story or spec and when preparing a release, whether or not it has a spec.
- **Session cleanup and handovers.** `tidy` retires the coordinator’s merged worktrees and archives eligible sessions. The cleaner supports a recorded release base, detached review worktrees and a dry run, and preserves ignored results before removal. Use `/handoff all` to ask known coordinators to save while they still have quota. It costs one turn per recipient. Milestone saves let you recover when a coordinator can no longer answer. In a fresh session, use `/handoff takeover` for the current checkout or `/handoff takeover all` from any folder to survey and choose repositories.
- **Other changes.** `/afk start` asks which repositories to cover and interviews you about their work, `ui-review-gate` adds grid mode, the compaction reminder bands are yours to choose in `/setup compaction` (now 85% and 95%), and Claude Code hooks launch in exec form, so a project's shell prefix cannot intercept them.

**Measured in use.** From 1 November to 12 December 2026 the plugin ran 4,846 delegated runs across 30 repositories with Claude Code, Codex and Antigravity: 82% were accepted, 78% on the first pass, in a median of 6 minutes. Between 13 November and 12 December, reviewers posted 1,307 reports on 269 of the 276 pull requests merged in this repository. Of the 276, 120 (43%) were sent back at least once. While the owner was away (from 11 November), 24 leases took 157 decisions and merged 51 pull requests; the owner later reversed 7 of the 31 decisions reviewed. In the 8 December 2026 baseline, each new session started with about 2,400 tokens from the plugin on Claude Code, 2,150 on Codex and 1,900 on Antigravity. The full tables, the other charts and how to reproduce them are in [Measured in use](docs/metrics/README.md).

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/metrics/delegation-dark.png">
    <img src="docs/metrics/delegation-light.png" alt="Delegated runs by model, 1 November to 12 December 2026: 4,846 finished runs in 30 repositories, 82% accepted, 78% accepted on the first pass, median 6 minutes. Claude Opus 5.5 ran 1,463 runs with 86% accepted; GPT-6.2 Sol 1,098 with 86%; GPT-6.1 Sol 785 with 84%; GPT-6 Astra 318 with 92%; Gemini 3.8 Flash 169 with 63%; Claude Sonnet 5.5 147 with 83%; the Gemini 4 models between 39% and 72%; Claude Fable 5.2 48 with 90%." width="800">
  </picture>
</p>

Release 0.3.7 ([release record](docs/specs/release-0.3.7.md)):

- **`/update` installs the official release.** Until now a plugin installed from a source that follows `main` got the build still being worked on. `/update` now switches it to the release: on Claude Code and Codex once the catalog pins it, and until then the installed plugin stays as it is; on Antigravity straight from the release tag. Type `/update dev` when you want the development build.
- **Helpers can push from the sandbox.** Answer yes to that question in `/setup delegation` and a run in the shared sandbox pushes by itself, with the login `gh` already holds. Codex runs that save their session also start there now.
- **Antigravity posts its own reviews.** `post_review.py --body-brief` reads the report from a file, without the redirection the Antigravity command line refuses.

Release 0.3.6 ([release record](docs/specs/release-0.3.6.md)):

- **One sandbox for every helper, opt-in on macOS.** `/setup delegation` can run every delegated Claude Code, Codex and Antigravity command-line run inside one set of limits, built on the open source `srt`. Inside it an agent still commits, uses `gh` and posts its own review. Off by default.
- **Fewer repeated reviews.** A posted review still counts after you merge the base branch into a pull request, when that merge changes nothing of the pull request.
- **A higher model can review a lower one.** Fable may review a change Opus wrote, for example. Another family reviews first; a higher model pinned to the review role takes over only when every other family is unreachable or out of quota.
- **One install at a time.** With several installs of a family, work goes to the first one with quota left, then moves to the next.
- **Current models and an earlier reminder.** Fable 5.2 replaces Fable 5.1, Mythos 5.2 runs only where you pin it, and on Claude Code the compaction reminder assumes 400K when you saved no number.

Release 0.3.5 ([release record](docs/specs/release-0.3.5.md)):

- **Reviews follow the files.** Docs-only changes need a docs review, code and instructions need code and security reviews, and UI changes also need a UI review. Optional auto-merge waits for the required approvals and passing hosted checks or, where the repository has none, a passing run of its check list.
- **Setup and routing.** Open a feature with `/setup <feature>` and check setup with `/setup doctor`. Setup can propose models and roles; each dispatch gets a model and effort for its work, and extra Codex installs can take assignments with their own quota.
- **Usage metrics.** Added consent-based events for merge-check outcomes, merges and heavy jobs. The dispatch ledger also records effort and available cached quota.
- **Briefs and sessions.** `brief-review` gives a technical reading before work starts. One-shot runs save no session, desktop task sessions can archive after merge, and Antigravity can take delegated work through its desktop transport.

Release 0.3.4 ([release record](docs/specs/release-0.3.4.md)):

- **Jev is retired.** The small host model is the only judge: `judge.py` makes no network call and reads no API key, `setup` no longer asks for a judge, and a `Judge: jev` line in your assignment matrix reads as the host model. Agents may still use the optional `typesafe-ai` skill under your own instructions, outside the plugin.
- **Codex reviewers post from their sandbox.** `post_review.py` keeps Codex's own loopback network proxy for `gh`, so a Codex review run started with the sandbox network proxy for `api.github.com` posts its own markers without full access.
- **Codex no longer waits on stdin.** `delegate_env.py` starts every delegated child with a closed stdin, so a `codex exec` started without `< /dev/null` cannot hang.

Release 0.3.3 ([release record](docs/specs/release-0.3.3.md)):

- **afk decides instead of blocking.** The afk check hook is gone: blocking is the host's own permissions and sandbox, and under a lease the agent runs `afk.py check` itself on every host. On Claude Code a stop hook sends a turn that ends without a current `idle` record (the repository's afk queue is empty) back to the decision ladder once, and a permission hook answers the host's prompts only from approvals the ladder recorded by request digest ([afk decider](docs/specs/afk-decider.md)). `/setup afk` can add Claude Code deny rules for the credential floor.
- **Plain afk lease commands.** `/afk start` prints the exact form of a lease command with this install's absolute `afk.py` path and a copyable `End a turn:` line, and the away line and the afk hooks' fixed texts say to run lease commands alone, with no shell variable, `;` or quotes: the permission hook allows only that form, so a variable form left a turn unable to end. A lease from before 0.3.3 now asks for `/afk stop` first.
- **afk goals.** Each repository under a lease keeps a queue: `afk.py goal --items-file <file>` appends items and prints the goal line for `/goal`; a park closes one item and the agent takes the next, `afk.py log --kind idle` is refused while an item is open, and the stop hook lets a turn end only on an `idle` record for the repository's current queue. `/afk start [hours]` wakes the session that already coordinates each repository set up for afk and reports merge blockers before you leave; plain `afk.py stop` is refused, so only your `/afk stop` ends the lease for every session ([afk goals](docs/specs/afk-goals.md)).
- **Breaking: afk has one mode.** `strict` is removed with its lists, categories, Merge answer and per-repository limits (`Max runs`, `Max runtime minutes`, `Max actions per hour`); `Lease hours` stays. Under a lease `afk.py check` refuses only the credential floor and the guards that are on; blocking anything else is the host's job, so write a host deny rule for what must stay forbidden while you are away. An old `Mode: strict` or limit line is not read: `afk.py start` says so in one line and starts as usual. A lease started before the update reads as invalid: run `/afk stop`, then `/afk start` ([afk one mode](docs/specs/afk-one-mode.md)).
- **Instruction files that stop afk or delegate.** `/setup instructions` lists lines in your existing instruction files that would stop them (a merge only where you approved it, an away rule of their own, machine facts) and proposes a replacement for each.
- **Compaction per session kind and per model.** On Claude Code the compaction nudge follows the threshold `/autocompact` saved for the session's model; setup can save a threshold for one model, remove per-model values that override yours, and shows a launch line, `CLAUDE_CODE_AUTO_COMPACT_WINDOW=<tokens> claude`, for a coordinator.
- **Background worktree cleanup introduced.** Version 0.3.3 started removing finished runs’ merged, clean, pushed worktrees. See [delegated cleanup](#delegated-cleanup) for the current procedure.
- **UI review gate.** A new skill, `ui-review-gate`, reviews what a change does to the interface beside the code and security reviews: responsive, accessibility (WCAG 2.2 AA), forms and design audit modes, read-only measurement snippets run in the browser your host already exposes, report-only by default and advisory.
- **Opt-in heavy-job gate on Claude Code.** `/setup delegation` can turn it on after its own question and a shown preview: a Bash command listed as heavy (`docker compose up`, `playwright test` and the rest of the built-in list, or your `- Heavy command:` lines) is refused unless it runs through `heavy_run.py`. It reads the command in memory only and allows on any error; `FNL_HEAVY_GATE=off` turns it off. See [heavy-job admission and status](skills/delegate/references/heavy-job-lock.md) for the effective load limits and their sources. From 0.4.0 the hook uses Claude Code's exec form, with absolute launcher and script paths. Its `Bash|Monitor` matcher also receives Monitor calls, but the gate makes no decision for them. If you already enabled the gate, rerun its preview and apply step in `/setup delegation` after updating.
- **Relay receipts** (removed in 0.4.3). A review posted for another family left one metadata receipt, with metrics consent.
- **How it differs from the hosts' own agents.** A README table and diagram set the plugin beside subagents, agent teams, `/swarm`, `/loop`, `/goal` and scheduled runs; [How it compares](docs/how-it-compares.md) had its host facts checked again on 2026-11-23.
- **Light checks skip the heavy-job lock.** A stored check that names test modules (`python3 -m unittest tests.test_x`) is saved light and runs at once; containers, databases, browsers and builds still queue for the lock. A list saved before 0.3.3 stays all heavy until you save it again with `/setup verify`.
- **UI review marker, opt-in per repository.** `/setup` can add a UI line to a repository's `## Agent skills` block; its pull requests then carry `ui=yes` or `ui=no`, and `merge_check.py` waits for a posted `kind=ui` review on a `ui=yes` head.
- **A ready `/compact` line.** At the compaction nudge the agent hands you a `/compact` line that ends with the command that reads the saved handover back, so you only paste and run it; `tidy` turns a session's remote access off before archiving it.
- **Quota readings follow their resets.** A cached reading counts while its pools' reset times are still ahead, not for a fixed 8 hours; after an unexpected reply the probe retries at the next reset, within 30 minutes to 5 hours; an API-billed Claude install shows no plan limits; a pool past its reset shows its reset time, not its old percentage.
- **Weekly quota floor.** `/setup quota` can record a floor per install, such as `claude/work=15`, so routing stops handing it work before its week runs out.
- **Spec Kit workflow runs and session titles.** `coding-router` covers `specify workflow` runs under the same depth gate, with gate verdicts left to you; the agent names every session in its first turn, and sessions it starts, in the title format.
- **Releases pin every host catalog.** Each release moves the catalog `ref` to the new tag for Claude Code and Codex alike, and a catalog pin takes the low-risk review lane.
- **Codex:** trust the plugin's hooks again with `/hooks` after the update; the compaction nudge, metrics and session-start scripts changed.

Release 0.3.2 ([release record](docs/specs/release-0.3.2.md)):

- **Breaking: the `fnl-` names are gone.** The 22 `fnl-` skill aliases are removed and the agents are `reviewer`, `security-reviewer` and `navigator`; type the current names. `/setup doctor` flags instructions that still use an old name.
- **Breaking: afk runs in `open` mode by default.** Under a lease every action runs except the credential floor, which refuses changing a credential and known forms of reading, printing, copying or sending a secret (see `afk.py rules`), with two guards on by default: the default-branch guard, enforced by `afk.py check` (no commit or push on the default branch and no force, delete or mirror push; `gh pr merge` and `gh api` ref writes are not covered), and, advisory, instructions from third-party content grant nothing. In `open`, afk's check enforces neither reviews nor `merge_check.py`: only server-side branch protection or a required `merge_check.py --ci-context` status gates a merge. The decision ladder, the merge-gate procedure and the kept-or-reversed review apply in both modes as advisory steps. Add `- Mode: strict` to `## afk` to keep the earlier rules; `afk.py rules` prints both modes.
- **afk overlay.** `/setup afk` lists instruction-file rules that still ask for your approval of an action your away rules allow and can write a local `AGENTS.afk.md` that overrides them while a lease is live; only `strict` protects that file, so under a live `open` lease the agents can rewrite it.
- **Setup asks better questions.** The afk mode comes first; `/setup delegation` picks helpers from one multiple-choice question built from the scan, then one picker per role; questions follow the language you write in.
- **Same-family reviews under an `open` lease.** `merge_check.py --fallback-family` accepts same-family markers with the fallback reviewer line.
- **Your accounts, your risk.** The README warns that delegation, reviews, `advisor` and the probes run other agents' CLIs headless under your own accounts.
- **afk check hook on Claude Code (removed after 0.3.2).** While a lease was live, a `PreToolUse` Bash hook judged each command as `afk.py check` does and denied Tier 3 answers and forms it could not read in full. It was removed on 18/11/2026: the agent runs `afk.py check` itself and blocking is the host's own permissions and sandbox; from 0.3.3 an afk stop hook and permission hook settle the stops instead of blocking ([afk decider](docs/specs/afk-decider.md)).
- **Proof after commits.** On Claude Code a `Stop` reminder asks for `verify` when this session committed the head and no passing receipt exists for it.
- **Easier compaction.** `/setup compaction` recommends a threshold (300-500K for a coordinator on a 1M model) and, on Claude Code, can write it for one repository; `tidy` hands you a ready `/compact <focus>` command on Claude Code, a bare `/compact` on Codex and `/new` or `/fork` on Antigravity.
- **Reviews and routing.** A same-family security fallback can be recorded for when no other family can review; a `Rework limit` under `## Reviews` caps rework rounds; the router judge step is gone; `advisor` routes through the assignment matrix.
- **Leaner skills.** Long skill sections load only when needed, and the session-start text carries the proof rule and the session title format.

Release 0.3.1 ([release record](docs/specs/release-0.3.1.md)):

- **Breaking: `## Agent levels` retired.** The assignment matrix is the only source of levels; `/setup delegation` moves old levels into it.
- **Breaking: the `verification` aliases are removed.** Type `checks` (renamed `verify` in 0.4.0).
- **New repository path.** The repository is now `finolabs/vibecode`; the plugin keeps its name. Installs of 0.3.0 and earlier stop seeing update notices, so update those once by hand.
- **Compaction nudge on Codex.** The nudge that asks the agent to save a handover before compaction first ran on Codex at the then-fixed bands of `model_auto_compact_token_limit` (else 90% of the window). Trust the plugin's hooks again with `/hooks` after the update.
- **Away leases decide more, merge safer.** Under a lease, an unknown request of an allowlisted shape (a repository's CI script, `make` target, module test run) goes up the decision ladder and runs once if approved, instead of parking; a merge needs a recent MERGE OK receipt from `merge_check.py --independent`, bound to the repository it verified.
- **Help for every skill.** `help` gains a page per skill, tips and troubleshooting.
- **Hosted merge check.** `merge_check.py --ci-context` posts the merge check as a commit status a branch ruleset can require.

Release 0.3.0 ([release record](docs/specs/release-0.3.0.md)):

- **Breaking: away rules per repository.** afk limits are counted per repository, and a repository may set its own limits, decided categories, deploy targets and production deploys in `/setup afk`. Outside a repository and in the strict state every category stops. Start a lease again with `/afk` after the update.
- **Breaking: only listed commands.** Under a lease, tags, releases and publishing run only when the exact command is a listed release target, tests only with a listed test command, and top-level files such as `TASKS.md` change only when listed. The account lists in `## afk` are every repository's default; a repository's own list replaces one whole. Run `/setup afk` to list them.
- **Breaking: an evaluation table before the deciders.** The host's small model gives each option a probability as data; the advisor runs only on a frontier or strong model the model table lists. `afk.py start` and `afk.py effective` show the rules that apply in the folder.
- **Away merges and branches.** A lease creates its own work branch, posts reviews and, when every other family is out of quota, merges on same-family reviews (two different models for enforcer or instruction changes).
- **Models per kind of work.** An assignment-matrix line may choose a model per kind of work and level, with a fallback when a quota pool is out (`/setup delegation`).

Release 0.2.6 ([release record](docs/specs/release-0.2.6.md)):

- **Breaking: one place for roles and the judge.** `## Agent roles` in `host.md` is no longer read; review roles and the Jev judge come only from the assignment matrix. Run `/setup delegation` to convert the section and give consent again; until then reviews follow the capability order and the judge is the host model.
- **Away leases end cleanly.** `afk.py check` adds an `end` line when a lease is missing, expired, stopped or exhausted, telling the agent to stop the loop it started; spent runs or runtime now answer `exhausted` instead of `limit` (breaking for scripts that match `limit`). A merge's `--head` record is bound to an allowed merge check, and the main checkout can remove a merged worktree.
- **Shorter first setup.** The beginner path asks only the essentials; the agent scan, companions and other extras wait for a later run or `/setup <feature>`.
- **README standard.** `plugin-packaging` ships a README standard and checklist with `readme_check.py`, and `versioning` runs it before a release. The README opens as a landing page with a Privacy section.

Release 0.2.5 ([release record](docs/specs/release-0.2.5.md)):

- **Shorter names.** Skills drop the `fnl-` prefix (`setup`, `coding-router`, `delegate`); typed old names still work. Session hygiene is now `tidy`, and `autopilot` is now `afk`.
- **Settings per repository.** A repository's check list, ledger and task settings, parallel limit and away choices live in its own `.finolabs/vibecode/` folder, and count only while they match what you approved. The old `host.md` sections are no longer read: run setup again in each repository.
- **Session health.** Claude Code gained a hook asking the agent to run `tidy` at two bands of your own auto-compact threshold, else of the context window; a context probe reads the session's real context size on request on Claude Code and Codex.
- **Cleaner delegation.** Runs record when they end, a hook reminds a session of its runs that have no outcome, stale ledger records are previewed per repository, and ZCode can take code and advice tasks.
- **Away mode.** `/afk start` prints a `/goal` line and starts a `/loop` on Claude Code; `/setup afk` inside a repository sets that repository's own choices. With push and merge allowed, an away session now does the whole own-branch flow itself: edit the plugin's source on a work branch, commit, open a pull request with a full description, post reviews, merge through the merge gate and clean up. What changes live behavior or reaches outside the repository still stops. Breaking: `afk.py check` exits 3 on Tier 3.
- **Session titles.** Titles start with one emoji for the kind of work, from a fixed set of 25 (`🐛 billing-api: fix webhook retries`).
- **Smaller things.** `shape` interviews you when you brainstorm or discuss a design, `worktree_sweep.py list` shows which worktrees are safe to remove after a merge, and the main checkout stays on the default branch.

[How it compares](docs/how-it-compares.md) with the hosts' own subagents, agent teams, `/loop`, `/goal` and scheduled runs.

Release 0.2.4 adds [repository checks](docs/specs/checks.md) you can run locally or in a cheaper CI workflow, and an [`/update`](docs/specs/update-onboarding.md) that walks you through what each new version adds.

Release 0.2.3 adds a [pause procedure](docs/specs/pause.md) for draining work before a restart (its skill was removed in 0.4.0), the [assignment matrix](docs/specs/assignment-matrix.md) that `route_pick.py` answers from, and [away decisions](docs/specs/away-decisions.md): a decision ladder, a record of who decided and a question gate during an away lease. See the [release record](docs/specs/release-0.2.3.md).

This pack owns the decisions between tools: routing, depth, delegation, gates and conventions. For the work itself it points to trusted skills and native commands from known publishers (Matt Pocock's skills, Cloudflare's security audit, Spec Kit, each host's own review commands) instead of rewriting them, and every such pointer carries a fallback that keeps the skill working when the companion is not installed.

### Delegated cleanup

After a delegated merge, when a spec or release ends or on request, `tidy` checks the current repository’s worktrees and archives eligible sessions the coordinator started. Preview the worktrees with `ledger.py clean-worktrees --dry-run`. Pass repeatable `--worktree <path>` to include a linked checkout even if no finished dispatch names it. The cleaner saves ignored regular files from `.finolabs/` and `evals/results/` in the main checkout’s `.finolabs/retired/<worktree name>/`. If the archive name is already used, the cleaner saves the results in a separate folder named for the worktree instance. Removing a worktree deletes ignored files outside those folders, such as a local `.env`. After previewing, copy out files you need or run `git worktree lock <path>` to keep the checkout. Never print the contents of a `.env` or similar file when copying it. The cleaner keeps a worktree when a live process is working inside it or when the local `lsof` check is unavailable.

For release integration, record the exact remote-tracking ref with `project_progress.py settings --set release-base=refs/remotes/origin/<branch>`. The cleaner also accepts a merged pull request at the worktree’s exact head when that head is an ancestor of the pull request’s remote base. By default, a ledger `start` or `finish` and the Claude Code merge notice can start the cleaner in the background. `FNL_WORKTREE_CLEAN=manual` keeps the direct command available and stops background runs. `off` disables cleanup. During a live away lease, the cleaner skips removals and a dry run reports the worktrees as kept.

### Compaction steward

After `setup` records your chosen native threshold, `tidy` checks supplied token usage with `scripts/context_steward.py`. The script returns `ok` below the preparation band (default 85% of that threshold) and `prepare` from that band to below the threshold. At the threshold it returns `wait` while a unit of work is unfinished, otherwise `compact`: ask you to compact, or propose a fresh session with a handover after the story closes. The host enforces its threshold; the model judges the safe boundary, with one bounded question to the small host model when needed. No threshold is invented, no session is started and no compaction command is sent automatically. A `compact` result with an unknown boundary still needs the agent to settle that boundary; it is not permission to compact.

On `prepare`, the working agent writes its handover through `python3 -I <plugin root>/scripts/handover_state.py write --session <id>` (optional `--repo <path>`), with UTF-8 text on stdin. `read --session <id>` returns only safe text younger than 24 hours. The local file is private (0600 in a 0700 folder), limited to 8 KiB, and never sent by these scripts or included in metrics; at most 20 files are kept. After compaction on Claude Code and Codex, the session-start hook budgets 9,500 UTF-8 bytes for its entire output. It shows the whole handover or an excerpt with the exact read command. Recent stored outputs appear only if there is room. On Claude Code, `handover_state.py check --session <id>` checks delivery and the first reply for the handover code. Writing the handover and running the threshold script are advisory agent actions; the scripts enforce the limits and action table. Vendor docs (07/11/2026; Codex 0.167.0) document SessionStart `source: compact` delivery on both Claude Code and Codex; live delivery/order in this plugin remains unverified. Claude Code PreCompact stdout feeds summary instructions; on Codex a plain-text reminder does not reach the model. Write the handover on `prepare`, before compaction (advisory, agent judgment). The standalone `tidy` skill carries the threshold script and keeps the manual handover procedure; automatic handover re-injection requires the plugin. See the [design and acceptance criteria](docs/specs/compaction-steward.md) and [privacy details](PRIVACY.md#compaction-handover).

Claude Code and Antigravity (not Codex): when you opt in through `setup`, your status line records the current context size (token counts only, no conversation content) with `scripts/context_snapshot.py record`. `read` and `check` then give the steward a fresh real reading, and, on Claude Code, session start shows it. Setup never edits an existing status line; it prints a recipe instead. See the [design](docs/specs/context-snapshot.md).

Claude Code and Codex, on request: where no status line runs, `context_snapshot.py probe` reads the session's context size from Claude Code's `/context` on a forked, unsaved copy of the session, or from Codex's app-server for an idle thread. It runs only the program you confirmed in `/setup quota`, never from a hook; `FNL_CONTEXT_PROBE=off` turns it off. See the [design](docs/specs/context-probe.md).

Claude Code compacts in the background and uses PreCompact to guide its summarizer. Use `/setup compaction` to preview and separately approve a native window. On Codex, one `UserPromptSubmit` hook uses only the latest token counts and the top-level native limit. At the chosen band (85% by default) of the threshold, capped at 90% of the window, it tells the agent to save the `tidy` handover, write back decisions and lessons, continue work and let Codex compact. `FNL_COMPACT_NUDGE=off` disables the reminder. Both hosts restore a saved handover at compact startup. [Design](docs/specs/compaction-nudge.md) · [Privacy](PRIVACY.md#compaction-nudge)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/session-health-dark.png">
    <img src="assets/session-health-light.png" alt="Tidy keeps titles current and reads context size from the status line or probe. After a Claude Code desktop refusal, a queued title applies on the next prompt. Codex gives one handover reminder at its configured band. Claude Code has no compaction nudge. PreCompact guides its summarizer and /setup compaction proposes autoCompactWindow. After compaction Claude Code and Codex declare a session-start hook that shows the whole saved handover when it fits, or an excerpt and a command to read it in full when cut. If an excerpt cannot fit, the hook can show just the notice and read command. Recent stored outputs appear only if room remains, and the saved release stage can appear when applicable. On Claude Code, a transcript check can verify the handover code in the first reply. Antigravity retains its opt-in compaction stop and manual handover. Coordinators save at milestones and low quota. For handoff all or a replacement, the outgoing coordinator stops its loop, safely settles runs it started, then verifies a handover with run states and blockers. The replacement surveys repositories, takes the ones selected by the user, checks the handover against Git, pull requests and the ledger, confirms holder status and updates the coordinator registry only with a verified session ID." width="920">
  </picture>
</p>

| Optional compaction control | Behavior and limits |
| --- | --- |
| [Antigravity compaction stop](docs/specs/compaction-stop.md) | Separate opt-in and preview in `setup`; a user-chosen 50000–20000000 byte limit can stop a `PreInvocation` with `invocationNum` 0 and ask for `/compact` or a fresh session (the fixed message still names `/compact`). Bytes exclude the system prompt and are only a rough proxy; no default is recommended. The local hook never reads transcript content or sends data, allows on errors, and stops again only after both 10% and 20000 bytes of growth. `FNL_COMPACT_STOP=off` disables it; previewed `--remove` removes its own group. Vendor docs through Antigravity 1.5.3 (07/11/2026) confirm user-level hooks; live delivery and TUI behavior remain unverified, as does the assumption that `invocationNum == 0` marks the first model call of each user turn. `/compact` may not exist; use `/new` or `/fork`. Changing the fixed script message requires approval from the plugin maintainers. See [privacy](PRIVACY.md#compaction-stop). |

### How the skills fit together

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/skills-architecture-dark.png">
    <img src="assets/skills-architecture-light.png" alt="A session-start hook points to the coding router, which sends open ideas to shape and routes work to delegation via the decision matrix, verification, review gates, and session and delivery skills. The handoff skill dispatches, saves on request, and supports saves and takeover across repositories. The tidy skill maintains titles, saves proactively and cleans up eligible delegated worktrees and sessions the coordinator started. Light test modules run in parallel and heavy batches run serially. Advisor goal checks completeness at story or spec close and release preparation. Status reports tasks, open pull requests, delegated runs and the recorded development build in chat. Its seven-day kept-task count uses existing consented events. Agents can load it. /setup covers user scope, /setup project covers the current repository, and /setup doctor diagnoses and offers fixes. Default shows one exact approval screen. Advanced offers a settings table and separate grants. The project Git row covers local config and excludes, and doctor offers separately approved fixes. A single project settings approval can save the release scale and review stance together. /setup shorten opens Token saver. Default lists review posting on its one screen; Advanced asks about it per family. Project setup can preview the Claude Code instruction import for separate approval. The output hook keeps failure lines and saves eligible full output locally. Compact startup prioritizes the saved handover and lists stored outputs only if room remains. It can also show the saved release stage. Codex gives one handover reminder at its configured band. release_stage.py names what comes next: grouped unit merges, the full suite with end-to-end tests, then one review pass of the kinds the gate names. Version code review can split into parts at the same head. All parts must approve. An eligible independent host subagent can review when regular independent routes are unavailable. After the last fix, the full suite runs again at the final head before main. In this repository, a drift review comes before the release pull request is marked ready. Security review uses the approved stance from the brief or applicable instructions." width="920">
  </picture>
</p>

### Life of a change

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/task-lifecycle-dark.png">
    <img src="assets/task-lifecycle-light.png" alt="State machine: Inspect (quota on demand), Path (pool fan-out), Depth (PR marker), Red, Change (context snapshot), Proof (worker tests, receipt at head and judge), Review, Merge ready and Release PR merged. In Delegation mode auto, the host writes specs, ordinary Markdown, plans and tasks, and delegates long documents, code, tests and reviews. Look for the unit’s open integration branch first. The opt-in Claude Code gate checks covered file writes, Bash and Skill calls. Ordinary Markdown shares a 12,000-character allowance per turn. The host gets two minor-edit calls for one office file per turn. A recorded keep or handoff opens recognized Bash starts. Literal git -C operands select the checkout. Held host writes go to a delegate or use a one-task exception via an approved code or the owner-typed /delegate host command. In release flow, writers test grouped units once while building. A grouped unit pull request merges into the release branch without owner approval on a clean merge and a passed build or syntax check. The pull request gets no separate test run or review. On the owner's request, Unit review level: Large brings review forward. Full units keep their required reviews. After all units merge, the full suite, including end-to-end tests, runs before one review pass over every commit, of the kinds the gate names. Earlier qualifying code approvals cover the commits they reviewed. Version code review can split into parts at the same head. All parts must approve. An eligible independent host subagent can review when regular independent routes are unavailable. Fixes get a focused review and test run. After the last fix, the full suite runs again at the final head before main. A qualifying round of a kind covers the fix and open findings. Release requires reviewed coverage, clean full-suite proof and security approval at the head. An eligible release pull request can merge automatically, and the owner still approves the tag and the publication. This repository also runs a hosted drift check on its own release pull request into main. Standalone pull requests carry their own checks and reviews. The advisor checks completeness before closing a story or spec and checks the release backlog before tag preparation, with or without a spec. Review sends a blocking finding back to Change for a new head. A review kind whose last two attempts are both REWORK and either blocking count is unknown or the later one is not lower, or whose third attempt at one head is still REWORK (so REWORK, APPROVE, REWORK at one head also stops), moves to Review stop: routing of that kind stops and names the /advisor goal proportion check. An owner continuation naming the checkpoint resumes routing for that run and leaves the stop due notice visible; a new head clears the checkpoint and the notice without a continuation. The notice never blocks merge. Separately, the Rework limit ceiling (2 to 4, with a built-in fallback of 4 and 3 saved by Default setup) counts distinct heads with REWORK across kinds, names the same proportion check when routing stops at it, and reports checkpoint due. An over signal (thinking, engineering or testing beyond what the criteria need) sends the host to the /advisor goal proportion check, whose answer is continue, narrow or stop. Two failed fixes of one invariant move Change to the product-edit Checkpoint, returning to Red with a design and a new failing test. Delegation runs with parallel pools (limits/caps), delegate_env allowlist and log_scan." width="920">
  </picture>
</p>

### Who takes which work: an example

[An example assignment matrix](docs/diagrams/assignment-matrix-light.html) ([dark](docs/diagrams/assignment-matrix-dark.html)) shows tiers for legacy assignments, including review and planning roles that setup now shows with the other assignment rows. A confirmed `decision-matrix.json` controls routing while the legacy section is absent or unchanged since conversion. Editing the legacy section makes it the routing source again. Quota is read live and drops an exhausted install or Antigravity pool. [A worked assignment matrix](docs/assignment-matrix-example.md) shows how legacy lines resolve for example tasks.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/assignment-matrix-dark.png">
    <img src="assets/assignment-matrix-light.png" alt="An example assignment matrix from host.md, not a rule: it routes only while no confirmed decision-matrix.json is in force; a confirmed file controls routing while this section is absent or unchanged since conversion, and editing the section makes it the routing source again. Rows of work against the agent families claude, codex and antigravity. Code L1–2: claude strong model (main); antigravity strong model (overflow). Code L3: claude frontier model (main); codex strong model (backup); antigravity frontier model (overflow). Code L4–5: claude frontier model (main); codex frontier model (backup); antigravity frontier model (overflow). Frontend, design, video, 3D: claude frontier model (main). Image generation: codex strong model (specialist). Planning (Spec Kit): claude frontier model (plan row). Code review: codex strong / frontier model (code review row); antigravity if no Codex route fits (fallback). Security review: codex strong / frontier model (security review row); antigravity if no Codex route fits (fallback). Advisor: codex strong / frontier model. Docs review: codex strong model. UI review: antigravity frontier vision model (UI review row · headless CLI); codex eligible fallback (routed as a code review). Coordination (grade, route, accept, merge): claude the coordinator session only (coordinator only). Setup shows review and planning roles with the other assignment rows. Each cell is a tier: route_pick.py prints the exact model and effort from the resolver (decision_matrix.py resolve). With the quota probe on, quota is read live for each install considered. An install with a failed reading is left out, and so is one below its threshold unless a named quota exception admits it. Among equally eligible installs of the same family, a 5-hour window with quota left can take precedence over an install without one. On Claude Code with the quota probe on, a typed /delegate grants a named install a quota exception for that turn. The quota threshold is the install's weekly floor, else quota_probe.reserve, else 5%. A reading of zero and a failed reading still refuse the run. For Antigravity, the reading is judged by the model's quota pool. Routing tries the next eligible candidate. A recorded login or sandbox block skips that install for up to 60 minutes. A later finish or sandbox pass for the same install clears the skip sooner. A later outside login pass clears a login block. The Antigravity offer list, read with its quota, filters out unoffered models. Within a routing row, an install with a usable quota reading takes precedence over no-limits gateways. Reviews go to a usable family outside the author's family first. The author's family is eligible only when no other family is usable. An eligible higher-model role pin can then take precedence, otherwise disclose the same-family fallback. An eligible independent host subagent can review when regular independent routes are unavailable." width="900">
  </picture>
</p>

### One delegated task, and a decision while you are away

In [One delegated task, dispatch to merge](docs/diagrams/delegation-sequence-light.html) ([dark](docs/diagrams/delegation-sequence-dark.html)), the coordinator gives the worker a brief and takes the exact host label and log stem from `ledger.py start --details`. The coordinator checks the worker’s own receipt. In release flow, grouped unit merges come before the full suite and version review. In [A decision while you are away](docs/diagrams/away-decision-sequence-light.html) ([dark](docs/diagrams/away-decision-sequence-dark.html)), the session running `/afk` gathers work, asks which repositories to cover and takes their questions in turn. The credential floor is checked first. GitHub organization and GraphQL requests and targets outside the covered repository are Tier 3, as are enabled default-branch guard refusals and unsafe requests.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/delegation-sequence-dark.png">
    <img src="assets/delegation-sequence-light.png" alt="The coordinator grades, routes and writes a self-contained worker brief with targeted tests, the release scale and its revisit condition for release units, and a no-knowledge-store-write constraint. With the quota probe on, quota is read live for each install considered. An install with a failed reading is left out, and so is one below its threshold unless a named quota exception admits it. Among equal installs of a family, routing prefers a 5-hour window with quota left. The Antigravity offer list, read with its quota, filters out unoffered models. Within a routing row, an install with a usable quota reading takes precedence over no-limits gateways. A quota exception names the install in both pick and start. A matching start uses the logged one-run grant. The worker follows the brief, skips the coding router, runs commands in the foreground and commits before reporting. PR commands, gates and review posting stay with the coordinator unless the brief says otherwise. One draft pull request holds the unit. ledger.py start --details prints the id, label, slug and log stem. Use the exact label in the host name field and the literal log stem with .log or .json for stdout, with --dispatch-id for launch. With the shared sandbox on, delegate_env.py tests a Claude Code install inside the sandbox before every wrapped run, with no earlier result reused. After a login or sandbox block, routing picks the next eligible install. The skip lasts up to 60 minutes and can end earlier after a later pass for that install. On Claude Code, including the desktop app, the run-name gate checks the direct dispatch description and applicable log name. It also checks the description of a background shell script launch carrying one literal id for an open run. The worker runs the checks due and reports. The coordinator scans the log and verifies the receipt without repeating the worker’s checks. ledger.py finish normally requires a passing receipt at the current head. A standalone pull request carries its own required checks and reviews. In release flow, writers test grouped units once while building. A grouped unit pull request merges into the release branch without owner approval on a clean merge and a passed build or syntax check. The pull request gets no separate test run or review. On the owner's request, Unit review level: Large brings review forward. Full units keep their required reviews. After all units merge, the full suite, including end-to-end tests, runs before one review pass over every commit, of the kinds the gate names. Version code review can split into parts at the same head. All parts must approve. An eligible independent host subagent can review when regular independent routes are unavailable. Fixes get a focused review and test run. After the last fix, the full suite runs again at the final head before main. Full, standalone and release merges use owner approval or eligible auto-merge. The generated review brief carries the approved scale and stance or points to the applicable instructions. Without an approved stance, security NEEDS-VALIDATION still blocks. The release gate requires review coverage, clean full-suite proof and security approval at its head. This repository also runs a hosted drift check on its own release pull request into main. Reviewers post their required markers and rule on blockers. Eligible approvals can carry across unchanged base merges. The coordinator pins the merge to the checked head and then removes eligible worktrees and archives eligible sessions it started." width="900">
  </picture>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/away-decision-sequence-dark.png">
    <img src="assets/away-decision-sequence-light.png" alt="The shared repositories.json registry lists repositories and their coordinator sessions. It grants nothing. The session where you type /afk collects questions, queues and blockers from every registered coordinator. Coordinators reply without starting work. After five minutes, the initiating session checks any missing reply from outside and marks it unverified. Only that session asks you to tick repositories, then asks each repository’s questions in turn. One machine lease covers the selected repositories. The initiating session notifies each selected coordinator, or prints the message for you to paste. Each coordinator checks coverage, reads its answers and queue, and sets its own host goal to the line the queue prints; when it has to wait, it starts a self-paced loop on Claude Code (/loop). Elsewhere, host prompts and questions work as usual, and check returns not-covered unless the credential floor applies, which it classifies first. After the credential floor, GitHub organization and GraphQL requests and targets outside the covered repository are Tier 3 and stay parked. The enabled default-branch guard and unsafe requests also park. A question or denied permission prompt goes through recorded rules, an evaluation table, an advisor and the host. The choice is checked again. On Claude Code, the permission hook then allows that recorded request once. With a live lease and no usable delegate, approval logged with a current host-task code opens one task on one branch for that turn. A logged quota grant names one install. The route pick previews the grant and the first matching start consumes it. Host rules and server-side merge gates still apply. /afk stop lists merges, decisions and parked work by repository. You mark each decision kept or reversed." width="900">
  </picture>
</p>

The [afk mechanism](docs/diagrams/afk-mechanism-light.html) ([dark](docs/diagrams/afk-mechanism-dark.html)) follows coordinator intake, the repository interview, the decide ladder and the stop report. `afk.py check` checks the credential floor first, then lease and target coverage. GitHub organization and GraphQL requests and targets outside the covered repository stay parked.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/afk-mechanism-dark.png">
    <img src="assets/afk-mechanism-light.png" alt="The shared repositories.json registry lists repositories and their coordinator sessions. It grants nothing. The session where you type /afk collects questions, queues and blockers from every registered coordinator. Coordinators reply without starting work. After five minutes, the initiating session checks any missing reply from outside and marks it unverified. Only that session asks you to tick repositories, then asks each repository’s questions in turn. One machine lease covers the selected repositories. The initiating session notifies each selected coordinator, or prints the message for you to paste. Each coordinator checks coverage, reads its answers and queue, then sets its own host goal. Elsewhere, host prompts and questions work as usual, and check returns not-covered unless the credential floor applies, which it classifies first. Each action goes through check. After the credential floor, GitHub organization and GraphQL requests and targets outside the covered repository are Tier 3 and stay parked. The enabled default-branch guard and unsafe requests also park. Questions and denied prompts go up the decision ladder, and the choice goes through check again. Under the live lease, when no usable delegate remains, an approved host-task code opens one task on one branch for the turn. The ladder can log a quota grant for a named install below its quota threshold. The quota threshold is the install's weekly floor, else quota_probe.reserve, else 5%. The first matching start consumes it. Host rules and server-side merge gates still apply. /afk stop lists merges, decisions and parked work by repository. You mark each decision kept or reversed." width="900">
  </picture>
</p>

The sources of all ten diagrams are in [`docs/diagrams/`](docs/diagrams/).

### Bricks, not a framework

The pack is a set of small skills that each do one job, plus a guideline that shows how we combine them. Follow the guideline, or assemble your own set.

The modular approach was inspired by the LEGO Group's turnaround under Jørgen Vig Knudstorp: a small set of parts that fit together. This project is independent of, and is not sponsored or endorsed by, the LEGO Group. LEGO is a trademark of the LEGO Group.

The main preferences are yours. They live in the machine settings (`delegation` and `agents`; the `## Delegation mode`, `## Routing` and `## Agents on this machine` sections of `host.md` until you convert). Setup asks about them:

- **Delegation mode.** `manual`: other agents get work only when you say so. `suggest` (default): the agent names who could take a task and waits for your yes. `auto`: the host writes specs and ordinary Markdown, including plans and tasks, routes and accepts. Delegate long documents, code, tests, reviews, fixes, audio, video and HTML. Office files go to a delegate first, with two calls per turn for one existing file or to place one finished file by plain `cp` or `mv`.
- **Agents.** Present agent families and user-confirmed allowed models. Delegation uses only present families; with no other family present it is off. A missing inventory keeps previous behavior and suggests a scan; an inventory older than 30 days prompts a stale warning once per session.
- **Routing.** `on` (default) or `off`. Off removes the Claude Code/Codex session-start router reminder; the skill still works when called by name. Antigravity's static always-on rule cannot honor this switch.
- **Parallel runs.** The user sets a total from 1 to 32 and optional per-family caps in `/setup project`. The limit is per repository; a missing setting defaults to 3 and a malformed one reads as unknown. [`parallel_slots.py`](docs/specs/parallel-instances.md) checks advisory capacity snapshots, not reservations; the ledger does not enforce these limits.

For Delegation mode `auto`, `/setup mode auto-gate on` offers a separate opt-in on Claude Code. The hook checks covered file writes, Bash writes and implementation Skill calls. The host and its subagents share 12,000 Markdown characters per turn. The crossing call passes. Hand off the rest with the written text as its start. A keep or handoff opens recognized Bash branch or worktree starts for 14 days. For a new worktree, record the handoff with `ledger.py start --kind implement --branch <name> --checkout <path>`, create the worktree separately, then dispatch. Literal Git `-C` paths select the checkout for Bash starts. The hook reads paths and commands in memory, allows silently on errors and skips Monitor. The host role is advisory outside the hook's coverage, including on Antigravity and Codex. See [auto gate coverage](skills/delegate/references/modes.md#auto-enforcement) and [troubleshooting](skills/help/references/troubleshooting.md#troubleshooting).

Hand off a denied host write or follow the [Host exception](skills/delegate/references/route.md#host-exception) when no agent is usable. On Claude Code you can also type `/delegate host <task>` to let the host do one task on the branch of its first held write or recognized branch start that turn. The exception binds immediately if the starting command also renames, copies or deletes a branch, including with abbreviated `git branch` options. A model Skill call grants nothing. Turn the gate off with `/setup mode auto-gate off` or `FNL_AUTO_GATE=off`. `merge_check.py` adds an advisory note about agent commits with no dispatch or keep. [Route evidence](docs/specs/route-evidence.md).

Setup is user-invoked on Claude Code through `disable-model-invocation: true`. Codex and Antigravity have no verified equivalent; their invocation policy remains unverified.

Type `/setup scan` to refresh which helpers are on this machine, and `/setup mode` to see or change Delegation mode and Routing; both show changes and ask for a clear yes before writing. Environment overrides (`FNL_DELEGATION_MODE`, `FNL_ROUTING`) win over the file; the mode command says when a write has no effect.

These settings govern hand-offs to another model family. Own-family sessions or headless runs follow project rules and may start without an offer for a project requirement or to spare context, with a one-line reason; they retain delegate authority limits. No setting weakens a gate: the review gates and the never-delegated list in `delegate` (merges, pushes, deploys, secrets) apply in every mode. What a setting guarantees depends on the host. It is agent judgment unless a hook or a host setting backs it; Codex hooks need your trust; Antigravity's always-on rule is a static file that Routing cannot switch off. So `auto` is never 100% automatic. `/finolabs-vibecode:help` explains this in plain words, and `/setup doctor` shows what your host enforces.

Suggested combinations, not presets (nothing selects a build for you):

| Build | What you get | Skills |
| --- | --- | --- |
| **Solo** | One implementer that plans before editing, proves its work and writes clean commits | `coding-router`, `verify`, `commit-messages` |
| **Reviewed** | Solo, plus pull requests held for the posted reviews their files need | Solo + `review-gate`, `security-review-gate` (and the `reviewer` and `security-reviewer` agents, which only the plugin install carries) |
| **Whole team** | Reviewed, plus coordination of the agents you have | Reviewed + `delegate`, `handoff`; optionally `advisor`, `status` |
| **Your own** | Any subset that fits how you work | Any skills; the delegation family needs `delegate` beside it |

Start any of them with `/setup` (on Codex, also `$setup instructions` right after). The lifecycle skills (`tidy`, `versioning`, `update`, `open-source-review`, `plugin-packaging`) fit any build when needed. Not sure? `/finolabs-vibecode:help` shows what each skill gives you and what you lose without it.

Published by [FINOLABS](https://github.com/finolabs) and listed in its plugin catalog, [finolabs/plugins](https://github.com/finolabs/plugins). Maintained by [Fioenix](https://github.com/fioenix).

It targets Claude Code, Codex and Antigravity from one `skills/` folder, and can hand tasks to ZCode. Release documented here: **0.4.8** (phase 0, under the `versioning` rules). See the [release record](docs/specs/release-0.4.8.md) for release evidence and [GitHub](https://github.com/finolabs/vibecode/releases) for published releases.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md). Report vulnerabilities as [SECURITY.md](SECURITY.md) describes.

## License

MIT. See [LICENSE](LICENSE).

## Acknowledgements

This pack stands on other people's work. Thank you to:

- **Matt Pocock** and [mattpocock/skills](https://github.com/mattpocock/skills) ([overview](https://www.aihero.dev/skills)), MIT. Its `/setup-matt-pocock-skills` and `/ask-matt` skills inspired `/setup` and `/finolabs-vibecode:help`; its user-invoked and model-invoked split, its grilling interview and its `writing-for-agents` guidance shaped how these skills are written, and `shape` learned its rounds of questions, recommended answers and split between facts and decisions from `grilling`. No text is copied, and the two packs are independent projects.
- [kepano/obsidian-skills](https://github.com/kepano/obsidian-skills) by Steph Ango, MIT, which `tidy` recommends for Obsidian vaults. Use `tidy` with the knowledge base you already use.
- [Cloudflare's security-audit skill](https://github.com/cloudflare/security-audit-skill), MIT, which the security gates recommend for audits.
- [Spec Kit](https://github.com/github/spec-kit) by GitHub, which `coding-router` routes through first.
- [Superpowers](https://github.com/obra/superpowers) by Jesse Vincent, whose process skills (brainstorming, systematic debugging, test-driven development, verification before completion, code review requests) carry the steps of the router's superpowers path.
- [Paseo](https://github.com/getpaseo/paseo), whose advisor, committee and handoff skills were the reference design for the delegation skills.
- Anthropic's [skills repository](https://github.com/anthropics/skills) and its `skill-creator`, and the [Agent Skills](https://agentskills.io) format that lets one `skills/` folder serve several hosts.
- The packaging documentation of [Claude Code](https://code.claude.com/docs/en/plugins/manifest-reference.md), [Codex](https://developers.openai.com/codex/plugins/build) and [Antigravity](https://antigravity.google/docs/build-plugins).
- [TypeSafe](https://docs.typesafe.ai), whose cookbooks informed the judge references.
- [act](https://github.com/nektos/act) ([install](https://nektosact.com/installation/index.html), `brew install act`) and [Dagger](https://github.com/dagger/dagger) (`brew install dagger/tap/dagger`), optional companions for running workflow jobs or containerized pipelines locally beside `verify`'s Lightweight CI; neither is installed, run or required.
- [Semantic Versioning](https://semver.org/), [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the [Contributor Covenant](https://www.contributor-covenant.org/version/2/1/code_of_conduct/).
