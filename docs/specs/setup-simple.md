# Simple setup: three commands, one table, separate grants

Status: implemented; for 0.4.1. Owner decision, 15/12/2026: the two example tables, O1 to O5 as recommended, and the removal of the beginner path and of Quick and Advanced.

The owner added Default and restored Advanced on 16/12/2026. [Default and Advanced](setup-default.md) describes the current entry choice. The flow below is Advanced. Since 0.4.4 the Default screen also lists auto-merge, review posting, the same-family security fallback and the afk permissions ([owner decision, 26/12/2026](default-autonomy.md)); "never offered" below holds for Advanced.

This document narrows [setup-restructure.md](setup-restructure.md) and [setup-defaults.md](setup-defaults.md). Where they disagree, this document wins. It never weakens a consent rule of `CLAUDE.md`: where they conflict, the `CLAUDE.md` rule wins.

## Why

The owner finds that setup has too many parameters. Counts at base `c833d4da`:

| Measure | Count |
| --- | --- |
| Command words in the `argument-hint` | 17, plus 2 refused aliases (`add`, `check`) |
| Approval blocks (`Yes:` lines) in the references | 60, a few of them templates |
| Run styles | 3 (beginner, Quick, Advanced) |
| Old-word mentions outside `skills/setup`, `docs/specs`, `CHANGELOG.md` | 521 in 107 files (126 more inside `skills/setup`) |

```sh
grep '^argument-hint' skills/setup/SKILL.md | sed -E 's/^[^[]*\[//; s/\].*//; s/ \[args\]//' | tr '|' '\n' | grep -c .
grep -r '^Yes:' skills/setup/references | wc -l
W='afk|auto-merge|companions|compaction|delegation|metrics|project|quota|release|roles|verify|instructions|convert|rollback|doctor|scan|mode'
git grep -ohE "[/\$]setup ($W)([^a-z-]|\$)" -- . ':!skills/setup' ':!docs/specs' ':!CHANGELOG.md' | wc -l   # -l | wc -l for files
```

Most answers are the same for everyone or can be read from the machine. Users answer them one by one today.

## The three commands

| Command | Does | Covers today's words |
| --- | --- | --- |
| `/setup` | Detects the machine, shows one table of recommended user-scope settings, asks one approval, then asks each applicable grant on its own | `delegation`, `roles`, `quota`, `afk`, `metrics`, `compaction`, `companions`, `instructions`, `mode`, `scan` |
| `/setup project` | The same, for the repository holding the working folder | `project`, `verify`, `release`, `auto-merge` (project scope) |
| `/setup doctor` | Runs the checks, then offers one fix per finding, each with its own approval | `doctor`, `convert`, `rollback` |

To change one thing the user writes a sentence after `/setup` ("use Codex for reviews", "turn on the load guard"). The sentence selects rows or grants. It never answers a consent question; "turn everything on" grants nothing. An ambiguous sentence gets one clarifying question.

## The flow

1. **Detect** (reads only, writes nothing, sends nothing, starts no program: agent programs are looked up on PATH with `command -v`). See "What is detected".
2. **Show the table**: setting, recommended value, why or where detected, scope saved in. Recorded values are shown as they are. Grants appear as rows with their current state, never as a choice inside the table.
3. **One approval** for every row that grants nothing: "Save the settings shown?" (neutral Yes and No, none preselected). The user may edit rows in a sentence first; the table is shown again after an edit.
4. **Apply**: before the yes every row is a read-only display, so no writer preview runs and no plan, lock, preview state or data folder is created. After the yes the agent runs each existing writer's dry run in table order, compares it with the value shown, and applies only an equal value with each writer's token or digest; a difference needs a new yes for that row. A writer that refuses is reported; the rest stand.
5. **Grants**: one neutral question each, in the order listed below, only when the feature can work on this machine and no answer is recorded (a recorded decline counts as an answer). Each keeps today's preview and wording.
6. **Report**: written, refused, skipped, still open, and the next step.

## What is detected (never asked)

| Fact | Source today |
| --- | --- |
| Agents present, executable paths, coordinator | `command -v`; versions only after the table's yes, which names that step (`agent_scan.py`) |
| Proposed model ids | `model_table.py` (tier table) |
| Recommended assignment and review roles | `matrix_setup.py recommend` |
| Data root, settings storage (converted or `host.md`) | `data_root.py`, `settings_setup.py check` |
| OS, cores, `srt` present | `host_limits.py`, `sandbox_setup.py` |
| Default branch, `origin`, GitHub or not, hosted CI present | git metadata, `.github/workflows` |
| Check and test commands | `checks_setup.py` (find step of `verify`) |
| Workflow (Spec Kit, work records, none) | read-only look in the repository; asked only when two fit |
| Instruction files present, Agent skills block present | file presence |
| Recorded answers and declines | canonical machine settings, `setup_features.py show` |
| Not detected: extra installs (`claude<suffix>`, `codex<suffix>`) | declared by the user in a sentence, as `setup-defaults.md` requires |

## Two kinds of setting

| Kind | Test | Asked how |
| --- | --- | --- |
| Grants nothing | Changes only how the plugin routes, names or shows work; sends nothing on its own; widens no permission | One approval over the whole table |
| Grants something | Turns on a hook that may deny, a probe or a program run, sends data off the machine, widens what an agent may do, or writes a permission into a host's own settings | Its own neutral question, as `CLAUDE.md` or the feature file requires |

## Example: `/setup` table (synthetic machine)

macOS, 12 cores, Claude Code 2.1.400 (coordinator) and Codex present, Antigravity absent, `srt` absent, no recorded answers.

| Setting | Recommended | Why, or where detected | Saved in |
| --- | --- | --- | --- |
| Data folder | `~/.finolabs/vibecode/` (keep) | `data_root.py`, default | pointer (none written) |
| Settings storage | `settings.json` | `settings_setup.py check`: fresh install | data root |
| Helpers | claude, codex | `agent_scan.py`: both on `PATH` | `agents` |
| Models: claude | `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5` | tier table, not checked against the account | `agents` |
| Models: codex | `gpt-6.3-astra`, `gpt-6.2-sol`, `gpt-6.1-terra` | tier table, not checked against the account | `agents` |
| Implementation | claude, levels 1-5 | coordinator | decision matrix |
| Code, security, docs, UI review | codex | strongest family other than the coordinator | decision matrix |
| Plan, advisor | claude | strongest planning model | decision matrix |
| Cost against quality | balanced | product default | decision matrix |
| Delegation mode | suggest | product default; `auto` is a grant below | mode |
| Coding guide at session start | on | product default | routing |
| Runtime settings passed to helpers | none | product default | listed only; each new name is G4 |
| Compaction threshold | leave Claude Code's own (`auto`) | no value set in Claude Code settings | none written |
| Save reminder bands | 85% and 95% | `CLAUDE.md` defaults | `compaction_stop.nudge_bands` |
| Companions | `vietnamizer`, `agybird` not installed: print install lines | `references/companions.md` | nothing stored |
| Instruction files | `~/.claude/CLAUDE.md` present; no draft now | file presence | nothing written |
| Grants (state) | all off, not asked yet | see "Questions that remain" | each its own area |

Grants then asked on this machine: quota probe, usage metrics, heavy-job gate, load guard, instruction check (5). Not asked: shared sandbox (`srt` absent), compaction stop (no Antigravity), auto mode and auto gate (mode is not `auto`), same-family fallback (no review posting yet), afk (not requested).

## Example: `/setup project` table (synthetic repository `example-shop`)

GitHub `origin`, default branch `main`, `.github/workflows/ci.yml` present, `.specify/` present, `CLAUDE.md` without the Agent skills block.

| Setting | Recommended | Why, or where detected | Saved in |
| --- | --- | --- | --- |
| Git | preview local excludes and config, named shared ignore removals and hook repairs | `git_setup.py report`; approve each change separately. Review general rules by hand and explicitly pick removals that can expose other paths or token-bearing files | Git local config, `info/exclude`, the root `.gitignore` and the pre-push hook |
| Agent skills block | add to `CLAUDE.md` (diff shown) | file present, block absent | `CLAUDE.md` |
| Workflow | Spec Kit | `.specify/` present | Agent skills block line |
| Checks | `unit=["npm","test"]`, `lint=["npm","run","lint"]` | `package.json` scripts | project checks list |
| Parallel runs | 3, no family caps | product default | project settings |
| Task file for status | `specs/001-cart/tasks.md` | newest Spec Kit tasks file | project settings |
| Deferred tests | on | product default | project settings |
| Release branch | off | no release branch found | project settings |
| Release scale | the smallest design and review stance that fit the version | applicable instructions or a proposal from repository evidence and earlier answers | approved project settings for a setup proposal |
| Local receipt | off | hosted CI present | project settings |
| Grants (state) | review posting for codex: not set; hosted CI runner: off (auto-merge is no row) | see "Questions that remain" | each its own area |

## What old words do in 0.4.1

Every word in today's `argument-hint` keeps working and is read as the sentence it names: `/setup quota` opens the quota grant, `/setup mode auto` opens the mode row and the auto question, `/setup convert` and `/setup rollback` open the matching doctor fix, `/setup scan` detects again and shows the helper rows. The menu goes, and the `argument-hint` becomes `[project | doctor | <what to change>]`. `add` and `check` keep today's one-line answer. The 521 mentions are fixed over time, each in a pull request that touches the file anyway; none needs fixing for 0.4.1.

## Auto-merge

Both scopes stay as they are (`reviews.auto_merge` and the project key `auto-merge`), off until their own question. Neither is a table row, a grant asked on its own, or a menu item: the 30/11/2026 decision that it is never offered stands. It is reached only by a request: a sentence after `/setup` ("merge my pull requests without asking") for user scope, after `/setup project` for project scope, or the old word `/setup auto-merge`. The feature file's questions, preview and second question run unchanged.

## What does not change

- Every script under `skills/setup/scripts` and its write rules (previews, tokens, digests, backups, expiry).
- Every grant's question text, preview and neutral choices; `interview.md`; data and privacy (`PRIVACY.md`).
- Recorded settings and their locations, shown as recorded; `/setup instructions` drafting and its per-file approval.

## Mapping of today's command words

| Word | New place |
| --- | --- |
| none (bare run) | `/setup` |
| `delegation`, `roles`, `mode`, `scan`, `compaction`, `companions` | rows of the `/setup` table; their grants as listed below |
| `quota`, `metrics`, `afk` | grants after `/setup`; opened directly by the word or a sentence |
| `instructions` | sentence or word after `/setup`; per-file approval kept |
| `project`, `verify`, `release` | rows of the `/setup project` table |
| `auto-merge` | request only (see "Auto-merge") |
| `doctor` | `/setup doctor` |
| `convert`, `rollback` | fixes offered by `/setup doctor` |
| `add`, `check` | unchanged refusal line |

## Mapping of today's questions

New place: **D** detected, **A** the one approval, **G** own question (rule in "Questions that remain"), **Dr** doctor, **X** dropped.

| Today | Question (short) | New |
| --- | --- | --- |
| `SKILL.md` | scope: user, project or both | X (command chooses) |
| `SKILL.md` | beginner path?; Quick or Advanced? | X (one flow) |
| `core.md` | convert settings to `settings.json`? | Dr; A on a fresh install |
| `core.md` | move data root?; copy records? | A row; G1 when the user changes it |
| `core.md` | save setup notes (read-back) | A |
| `core.md` | hide local files; Agent skills block | A (block diff shown in the table) |
| `core.md` | how does the repository keep its plan? | D; asked only when two fit |
| `scan.md` | model ids (free text); save helper list | D, A |
| `mode.md` | preferences; save preferences | A |
| `mode.md` | allow `auto`; auto gate | G2, G3 |
| `menu.md` | explore each extra; decline record | X (table and sentences replace it) |
| `menu.md` | draft instructions? | A row "no draft now"; sentence opens it |
| `matrix.md` | use recommended; helpers; roles; per-helper text; save | A |
| `matrix.md` | convert to decision matrix; four preferences | Dr (legacy only); A rows |
| `delegation.md` | save host config | A |
| `delegation.md` | parallel runs; family caps | A (project table) |
| `delegation.md` | named runtime settings per family | A row that lists names; G4 per new name, never the one approval |
| `delegation.md` | each Antigravity test command | G5 (project) |
| `load-guard.md`, `heavy-gate.md` | turn on | G6, G7 |
| `sandbox.md` | extra folders and hosts (text); sandbox; Claude Code dispatch permissions; auto mode rule | G8 (text inside its preview), G9 |
| `roles.md` | instruction check | G10 |
| `roles.md` | review posting per family; Antigravity rules per rule; save rules | G11 (project) |
| `security-fallback.md` | same-family fallback | G12 |
| `quota.md` | probe consent; section apply; weekly floor (text) | G13 (floor shown in its preview) |
| `metrics.md` | usage metrics; Antigravity hook | G14, G15 |
| `compaction.md` | choose threshold; value; bands; save | A |
| `compaction.md`, `context-reading.md` | context reading per host; status line plan | G16 |
| `compaction.md` | Antigravity stop; save its preview | G17 |
| `companions.md` | kinds of work; show install per companion; review tool | A row; printing needs no question |
| `afk.md` | repository list | A (when afk is opened) |
| `afk.md` | scope; two guards; apps; hours; save | G18 (one afk interview, each permission its own question) |
| `afk-native-rules.md`, `afk-decisions.md` | native deny rules; decision excerpts | G19, G20 |
| `afk-project.md` | repository away rules; overlay entries | G21 (project) |
| `instructions/procedure.md` | save each instruction file | G22 |
| `project.md` | ledger link; task file | A (project) |
| `verify.md` | save list; local receipt; merge-tree budget | A (project) |
| `verify.md`, `verify-cloud.md` | pre-push hook; cloud workflow file | G23, G24 (project) |
| `release.md` | deferred tests | A (project) |
| `release.md` | hosted CI runner on or off | G25 (project) |
| `release-flow.md` | release branch | A (project) |
| `release-flow.md` | dev build; its commands; changes data? | G26 (project; commands and backup inside its preview) |
| `auto-merge.md` | user scope; project scope; keep asking here | G27 (request only) |
| `check.md` | smoke task; each fix | Dr |

## Questions that remain

| # | Question | Why it stays on its own |
| --- | --- | --- |
| G1 | Move data root and copy records | moves the user's records; copy approval bound to a digest |
| G2, G3 | Auto mode; auto gate | [Auto gate](../rules/exceptions.md#auto-gate): opt-in in setup |
| G4 | Pass a new variable's value | hands a possibly credential-bearing value to a helper; the writer treats each new name as a consent key |
| G5 | Antigravity test command | writes a permission into Antigravity's settings |
| G6 | Load guard | [Load guard](../rules/exceptions.md#load-guard): own consent question and preview |
| G7 | Heavy-job gate | [Heavy-job gate](../rules/exceptions.md#heavy-job-gate) |
| G8, G9 | Shared sandbox; dispatch permissions and auto mode rule | [Shared sandbox](../rules/exceptions.md#shared-sandbox); host permission write |
| G10 | Instruction check | sends instruction lines to the provider |
| G11 | Review posting | token or allow-rules; posts to GitHub |
| G12 | Same-family security fallback | [Same-family security fallback](../rules/reviews.md#same-family-security-fallback): own neutral question and preview |
| G13 | Quota probe | [Quota probe](../rules/exceptions.md#quota-probe): opt-in, user-confirmed executable paths |
| G14, G15 | Usage metrics; Antigravity hook | [General hook rule](../rules/exceptions.md#general-hook-rule): metrics off until consent |
| G16 | Context reading | writes the host's status line; runs the context probe |
| G17 | Compaction stop | [Compaction stop](../rules/exceptions.md#compaction-stop) |
| G18 to G21 | afk permissions, guards, native rules, excerpts, overlay | widen or limit what agents do while away; excerpts leave the machine; overlay under [afk overlay](../rules/exceptions.md#afk-overlay) |
| G22 | Instruction file write | user-authored content, per-file backup and digest |
| G23 to G26 | Pre-push hook; cloud workflow; hosted CI runner; dev build | write git hooks or shared CI files, or run commands |
| G27 | Auto-merge | [Auto-merge](../rules/reviews.md#auto-merge): own consent question; never offered |
| G28 | Output cutting; its Antigravity hook | [Output hook](../rules/exceptions.md#output-hook): stores tool output on the machine; writes the user's Antigravity hooks file |

## Before and after

Desk counts from the reference text, not a live run. Fresh machine: the example above. Worst case: Claude Code, Codex and Antigravity, macOS with `srt`, one GitHub repository, two sensitive variable names, two Antigravity test commands, nine Antigravity rules, three instruction files, four companions, every feature opened, nothing recorded.

| Measure | Before | After |
| --- | --- | --- |
| Commands | 17 words (+2 refused) | 3 (+ sentences; old words still read) |
| Run styles | 3 | 1 |
| Questions, fresh machine, user scope | 14 to 18 in Quick (9 beginner), no grant asked | 6 (1 approval, 5 grants) |
| Questions, fresh machine, project scope | 4 | 2 (1 approval, review posting for one family) |
| Questions, worst case, both scopes | about 122 | about 52 (29 user, 23 project) |

## Decisions this replaces

The owner confirmed these replacements on 15/12/2026.

| Decision | Date | Source | Replaced by |
| --- | --- | --- | --- |
| Short core plus features on demand; scope question on a bare run | 07/11/2026 | `setup-restructure.md` "Decisions settled (owner, 2026-11-07)", A, B | three commands |
| Declined features remembered so a bare run skips them | 07/11/2026 | `setup-restructure.md` | declines still read; no menu to skip |
| Quick and Advanced modes; Quick companion multi-select | 07/11/2026 | `setup-restructure.md` F | one flow; companions a table row |
| Beginner path | 14/11/2026 (0.2.6, PR 266) | `release-0.2.6.md` | one flow |
| Beginner threshold step and its byte budget | 17/11/2026 | `release-0.3.2.md` | threshold a table row |
| `/setup <feature>` as the feature entry | 28/11/2026 | 0.3.5 owner decisions | sentences; words kept in 0.4.1 |
| "In every mode these keep their own question": host config, roles, compaction threshold | 07/11/2026 | `SKILL.md`, `setup-restructure.md` B | the one approval (they grant nothing) |
| Ask "Use the recommended assignment?" first | 0.3.5 | `setup-defaults.md` 2 | rows of the table |
| Work types asked as a normal question | 01/12/2026 | `setup-defaults.md` 3 | a table row edited by sentence |

Kept: auto-merge never offered (30/11/2026); every consent exception of [docs/rules/exceptions.md](../rules/exceptions.md), which names `/setup compaction` for the nudge bands (08/12/2026); the word still works, the bands are a table row the user approves or edits, and the defaults are those the rule sets. A later pull request may update that wording; the rule's text is not changed here.

## Acceptance

- `argument-hint` lists only `project`, `doctor` and a sentence; a test asserts each of the 17 old words still selects its procedure.
- A bare run asks no scope or run-style question and at most one approval before grants.
- No grant in "Questions that remain" appears as a row choice or inside the one approval; a test or eval checks each.
- Each grant is asked only when its feature can work here and no answer is recorded; auto-merge is never asked unprompted.
- One script change only: `matrix_setup.py recommend --detected <host>:<families>`, a read-only argument that takes the families `command -v` found before the scan is saved, so a fresh machine sees the recommended assignment in the first table. It reads no new file, writes nothing and refuses unknown families (decided while the owner was away, 15/12/2026, for the owner to confirm). The tests that pin setup text (`test_native_sweep`, size limits) are updated in the same pull request.
- Docs in the "Docs that describe the product" list (`README.md` setup table, help pages, `check.md`, `upgrades.json`) describe the three commands.
- The fresh-machine count of the example holds in a recorded live run on one host.

## Settled decisions

The owner settled O1 to O5 as recommended on 15/12/2026.

| # | Question | Decision (15/12/2026) |
| --- | --- | --- |
| O1 | Ask every applicable grant on a fresh run (6 questions), or show grants as rows marked off and ask only those the user names (1 question) | Ask them, as proposed: an unasked opt-in is easy to miss; the list is short once detection skips what cannot work |
| O2 | Agent skills block and compaction threshold inside the one approval with the diff shown, or their own question | Inside the approval: they grant nothing and the writer still checks the digest |
| O3 | Tell the user when an old word is used | No notice in 0.4.1; add one in 0.5.0 if the words are retired |
| O4 | Show auto-merge in the project table | Only when it is on, as a read-only row, so an active grant is visible; never when off |
| O5 | Move review posting and Antigravity test grants to `/setup project` | Yes: both are per repository |

## Roles in delegation (owner decision, 15/12/2026)

Remove the roles entry from setup. Review and planning roles are assignment rows edited through `/setup delegation`.
The former word opens that same flow with a one-line notice. G10 has its own instruction-check page. G11 and G12 stay in project setup, with review posting leading to the separate fallback question. Saved assignment lines and legacy migration keep their formats.
