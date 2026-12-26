# Route evidence: delegate by the matrix, per branch

Status: accepted; the owner approved the rule text in "Rule text" and decisions D1 to D6 as recommended on 15/12/2026; the owner approved the handoff and file-target rules on 16/12/2026. The branch-write rules below record the development design. The host role gate governs writes in 0.4.1.

> The [host role gate](host-role-gate.md) supersedes the historical write, subagent, denial-count and keep rules below for 0.4.1. Current decisions still open recognized Bash starts for 14 days. The lexical start grammar and route evidence remain applicable.

## Problem

Measured on one machine since 08/12/2026 (see "Cost"). In repository A, 28 implementation dispatches (13 accepted) stand beside 231 non-merge commits, and many sessions opened for one task wrote the code themselves. In repository B, 178 dispatches (113 accepted) stand beside 373 commits. Commit trailers do not tell a host's own work from a delegated run of the same family, so the first figure is an indication.

Before the per-branch design, the auto gate used an eight-hour repository window ([auto gate start of work](auto-gate-start-of-work.md)). The earlier design had four gaps.

1. A keep opened every later task in the repository during the eight-hour window.
2. `needs-context` passes on the agent's word.
3. "Task sessions are keeping" is advisory.
4. Nothing at merge compares commits with dispatches and keeps.

The owner agreed (15/12/2026) to specify three changes:

1. The auto gate decides per branch: each new branch needs its own dispatch or recorded keep.
2. `merge_check.py` names commits with neither a dispatch nor a keep. A note only; blocking is a later decision, after measuring.
3. `needs-context` states what context is missing and why it cannot go in a brief.

## Design in short

- The gate's bucket becomes (repository, branch): the repository is its common Git folder, so linked worktrees share it; the branch is read from `HEAD`. File tools and recognized Bash starts share a branch's 14-day denial window. For 14 days from recording, a keep opens writes and starts, and a handoff opens starts and subagent writes. A host file write after a handoff requires a keep.
- `ledger.py start --kind implement` and `record.py keep` write the decision for the branch of their checkout, or for `--branch <name>` before the branch exists.
- A keep also appends one `keep` line to the ledger. A dispatch start records the checkout's head. No new store.
- `merge_check.py` ties each agent commit of the pull request to a dispatch range or a keep by ancestry, and prints one `note` naming the rest.
- A keep with `needs-context` must carry `--missing <word>` from a fixed list. No free text.

## Part A: the gate per branch

**Bucket.** For Bash starts the hook walks up from its working folder to the nearest `.git` entry. For writes it resolves the edited file's path and walks up from its nearest existing parent folder to the nearest enclosing checkout. A nested worktree belongs to its own branch. It then reads at most three small files, each opened no-follow, regular, at most 1 KiB: the `.git` file of a linked worktree (its `gitdir:` line), that folder's `commondir`, and `HEAD`. The repository key is the first 12 hex of the SHA-256 of the real path of the common Git folder. The branch key is the first 12 hex of the SHA-256 of the full ref name `HEAD` points to (`refs/heads/<name>`). The state file is `<repository key>-<branch key>.json` in the existing `state/auto-gate` folder. It holds `decision` and `decided` when present, plus `denied` and `denial_count` when denials are recorded. No branch name or path is stored.

**Bash starts of work.** The grammar of a start of work is unchanged. When the create option names the branch with a literal word, the claim is for that new branch, not for the branch of the working folder. When the branch is not a literal (a variable, a substitution), or `git worktree add` names no `-b` or `-B`, the Bash call is no decision; file writes in the new checkout are gated on their own branch.

**Eligible calls.** A keep permits both kinds of call. A handoff permits recognized Bash starts and file writes from a subagent identified by a non-empty string `agent_id`. Other matching calls use the shared denial count. The undecided denial names `ledger.py start --kind implement --branch <name> --checkout <path>` and `record.py keep --branch <name>`. After a handoff, a host write gets its own denial asking for a keep with a reason. Repeat the same call after the required decision. A plain retry consumes the next denial.

**Lifetime.** The denial window runs for 14 days from its first denial. The latest decision is current for 14 days from `decided` and clears any prior denial fields. A denial after a handoff is stored alongside the decision and preserves `decided`. When the decision expires, the branch is undecided. Under the existing lock, a writer retires expired records and the oldest records beyond 256 files per repository key. The older eight-hour repository files are ignored.

**Denial cap.** The atomic state update under the existing lock counts at most three denials. At the cap each later call in the window prints one fixed `hookSpecificOutput.additionalContext` line saying either no keep or handoff is recorded, or no keep is recorded after the handoff. It omits `permissionDecision` and proceeds through normal host permissions. The branch format from 0.4.1 development builds remains readable: a current decision is honored and `denied` without a count counts as one. A count must be an integer from 1 to 3 with a valid `denied` timestamp. Invalid state allows silently.

**Known limits.** A second task on a branch with a current keep gets no separate prompt. The Claude Code gate leaves shell writes through Python, `sed` or other commands to normal permissions. A host can write through its own subagent after a handoff.

**Who writes a decision.**
- `ledger.py start --kind implement` writes `handoff` for the branch of `--checkout`, or for `--branch <name>` when given. For a future checkout and a named branch it uses the repository of the coordinator's working folder.
- `record.py keep` (the `delegate` copy) writes `keep` for the branch of its working folder, or for `--branch <name>`.
- For a new worktree, record the handoff with `--branch <name>` and `--checkout <path>` pointing to the future worktree. Create it in a separate Bash call, then dispatch. Record a keep with `--branch <name>` before creating a branch for work kept by the host.

**No decision** (the gate prints nothing):
- a detached `HEAD` (no symbolic ref) or a `HEAD` the reader cannot parse, also when a Bash start of work names the new branch;
- a `.git` entry, Git folder, `commondir` or `HEAD` not owned by the user or writable by group or others. An unborn branch is not on this list: telling it apart needs a ref read beyond the three files, so it is gated like any branch;
- worker mode (`FNL_RUN_ROLE=worker`, [worker mode](worker-mode.md)): the environment may only turn the gate off, so this keeps the opt-in rule; the coordinator's dispatch already decided the branch;
- a missing or invalid file target, a resolved target outside Git, or one under its checkout root's `.finolabs/briefs/`, `.finolabs/notes/` or `.finolabs/logs/`. A repository that tracks these folders loses gate coverage there. A symlink out of these folders is evaluated at its resolved target. Target paths stay in memory and only path metadata is inspected. The edited file's content is never read.
- every error, oversized or malformed input, and unsafe state.

**Unchanged.** The opt-in in setup, the Delegation mode `auto` read from the canonical settings only, `FNL_AUTO_GATE=off`, the launch boundary, `onFailure: continue`, the lexical reader and its limits, Monitor, no command text stored, no metrics event from the hook, no network, and no coverage of Codex or Antigravity.

## Part B: the records

**Dispatch.** `ledger.py start` adds `head0`: the 40-hex head of `--checkout` at start, read with the bounded readers `bind-head` uses, or `null`. `ledger.py finish --head` already records the end head for an implementation. For an explicit future `--checkout` whose parent exists, `start` records the digest of the resolved path as `checkout_id` and leaves `checkout_instance` empty. The digest lets `finish` validate the passing receipt for that checkout once created. Cleanup gains no ownership from this record.

**Keep line.** An allowed keep of the `delegate` copy appends one line to the ledger under its lock:

| Field | Value |
| --- | --- |
| `event`, `ts` | `keep`, ISO time |
| `project` | the ledger project name, as for `start` |
| `kind`, `level`, `tasks`, `reason`, `route_by` | as on the command |
| `missing` | the fixed word, only with `needs-context` |
| `head` | 40-hex head of the working checkout, or `null` |
| `branch` | the 12-hex branch key of Part A, or `null` |
| `checkout_id`, `coord_session` | as for `start` |

Limits: one line of at most 1 KiB; written only when the keep is allowed (a refused keep writes nothing); `load()` skips `keep` lines as it skips `bind` lines, so summaries and acceptance counts do not change. Retention: the same as dispatch lines in the same file, kept until the user removes them. The line is written in every Delegation mode and whether the gate is on, like the receipt. Other copies of `record.py` print the receipt and one warning, as for routing.

## Part C: the merge note

**Commits checked.** Non-merge commits in `base..head` of the pull request that carry at least one `Co-Authored-By` trailer (agent work). Commits with no trailer (the owner's own) and merge commits, base merges included, are not named.

**A commit C is tied:**
- to a dispatch D when D is an implementation dispatch with a finish head H, C is H or an ancestor of H, and C is not `head0` of D or an ancestor of it; for a record without `head0`, C's committer time must be at or after D's start;
- to a keep K when C has K's `head` as a proper ancestor, and K's `head` lies in the range or equals the merge base, or K's `branch` equals the branch key of the pull request's head branch;
- by nothing else. Ledger bindings (`bind-head`) prove a family, not a route, so they tie nothing.

**Record selection.** Pair starts and finishes against the bounded ledger snapshot so duplicate records remain doubtful. The record limit counts the two records of each candidate implementation dispatch and each candidate keep for this pull request. Keep candidates meet the head or branch conditions above. An implementation dispatch with `head0` can be found by either endpoint in the range or by its recorded branch. Other candidates must have finished at or after the earliest commit time in the range. A matching timestamp alone ties no commit.

**Output.** One line among the existing notes in every local deciding mode gives the count of agent commits with neither a dispatch nor a keep and up to 10 short SHAs. It prints nothing when all are tied. An unreadable ledger, a missing candidate object, more than 500 commits, or more than 2,000 candidate ledger records yields `note  route evidence: not checked (<fixed cause>)`. The note changes no verdict, exit code or auto-merge answer. It reads the local ledger and local Git and sends nothing.

**Before blocking is proposed**, measure for four weeks per repository: pull requests with a named commit, named commits per pull request, the share the owner judges legitimate (coordination commits, conflict fixes, `never-delegated` work done before the keep), keep reasons and `missing` words, and gate denials per branch from the metrics the user consented to. Blocking needs its own owner decision and rule text.

## Part D: needs-context

`record.py keep --reason needs-context` requires `--missing <word>`; any other reason refuses it. Usage error, exit 2, no decision otherwise.

| Word | What is missing and why a brief cannot carry it |
| --- | --- |
| `live-state` | state held by a running process, debugger or app session in this conversation that a delegate cannot attach to |
| `user-turns` | the work needs the user's answers turn by turn while it runs |
| `observed-only` | evidence seen only here (output, screen) that is gone and cannot be reproduced or pasted |
| `too-large` | context from this conversation, in no file, that would make the brief longer than the work |

No free text is stored. The word goes to the ledger keep line only; the metrics `kept` event is unchanged. `keep-receipt.md` keeps today's definition and adds that a chat decision, code, specs and files never justify a word.

**`PRIVACY.md` text needed** (auto gate section, replacing the state bullet):

> With the auto gate enabled, `<data root>/state/auto-gate/<repository key>-<branch key>.json`: the first 12 hex characters of SHA-256 of the real path of the repository's common Git folder, and of the claimed branch's full ref name, in the filename; `decision` (`handoff` or `keep`) with its ISO timestamp `decided` when recorded, plus the ISO timestamp of the first denial (`denied`) and an integer count from 1 to 3 (`denial_count`) when denied. To find them, the hook reads only the `.git` file of a linked worktree, `commondir` and `HEAD`, each at most 1 KiB, and keeps neither path nor branch name. The file tool's target path is read in memory to find its checkout. The hook never stores, logs or sends it and never reads the file's content. State counts for 14 days, at most 256 files per repository. It stores no task label or session id and sends nothing.

And in the ledger section: "An allowed keep adds one local ledger line: time, project name, kind, level, task count, reason, route source, a fixed `missing` word for `needs-context`, the checkout's head commit, the branch key, the checkout identity digest and the hashed coordinator session. `merge_check.py` reads these lines and local Git to print a route evidence note; it sends nothing."

## Small work

A one-line fix needs one command before the first write: `record.py keep --tasks 1 --level 1 --reason <reason>`. It routes in process from cached quota, starts nothing and writes the branch decision. Decision D3 accepts `brief-costs-more` for exactly one task at level 1 against any route. A coordinator making a small correction to handed-off work records this keep first.

## Cases

| Case | Gate | Merge note |
| --- | --- | --- |
| Delegated run in worker mode | no decision | tied by its dispatch range |
| Base merge | allowed on a decided branch; merge commits are not gated as writes | merge commits not named; conflict edits inside a merge are not seen |
| Sub-branches of one unit | each sub-branch needs its dispatch (`--branch` at `ledger.py start`) | each task's commits tied by its dispatch |
| Integration branch | the dispatch that seeds it opens the start. The host needs a keep before writing | coordinator commits named unless a keep covers them |
| Away lease | same rules. The gate reads no lease. After a handoff, record a keep before retrying the host write or leave the work to the delegate. A keep stays the agent's own judgment under afk "Decide" (advisory) | same |
| Codex or Antigravity coordinator | not covered (no hook) | covered: their keeps and dispatches use the same scripts |
| Detached head | no decision | covered by ancestry |
| Resumed branch | the current decision governs. Without one the count resumes or resets after 14 days | unchanged |
| Branch renamed | new name, new bucket, up to three denials | ancestry, not names, ties commits |
| Branch made by another session | that session's decision counts for every session on the machine | a keep covers later commits on the branch, by whoever made them |

## Cost

The table records the original per-branch estimate, before the cap rose to three denials.

Counted on 15/12/2026, read only. Git: `for-each-ref refs/heads`, the reflog of each branch (its oldest entry as creation) and the `HEAD` reflog of each listed worktree ("checkout: moving to" names). Ledger: project, kind, times and outcome of implementation starts since 08/12/2026 00:00 (UTC+7). A branch counts as "near a dispatch" when an implementation start of its project lies between 60 minutes before and 30 minutes after its creation. The earlier prompts are bounded by greedy 8-hour windows over branch creations.

| | Repository A | Repository B |
| --- | --- | --- |
| Implementation dispatches (accepted) | 28 (13) | 178 (113) |
| Branches seen created since 08/12 | 24 | 27 |
| Near a dispatch / other | 6 / 18 | 25 / 2 |
| Earlier gate: at most one denial per 8-hour window | 6 | 5 |
| Original estimate with dispatch recorded first: one denial per other branch | 18 | 2 |
| Extra prompts, likely (other branches minus today's windows over them) | +13 (18 - 5) | +1 (2 - 1) |
| Extra prompts, upper bound (every branch denied, minus today) | +18 (24 - 6) | +22 (27 - 5) |
| Agent and owner commits since 08/12 (non-merge, all refs) | 231 | 373 |
| Outside every dispatch's start-to-finish time | 192 | 28 |

The last row estimates the point 2 note: no keep line exists yet, so every commit outside a dispatch would be named, less those with no trailer. It uses time, not ancestry: a host commit made while a dispatch ran counts as tied, so it is a lower bound for repository B.

What the count cannot show: branches and worktrees already deleted (repository B shows 27 branches for 178 dispatches), so B's figures are low; whether agents would pass `--branch` before creating a branch; today's real denials (gate state and metrics were not read); the earlier per-worktree buckets, which were counted separately; Codex and Antigravity sessions, which the hook does not cover; how many named commits were legitimate.

## Rule text

Approved by the owner on 15/12/2026, including the revision to the three-denial cap and silent error handling. It replaces the auto gate exception, now in [Auto gate](../rules/exceptions.md#auto-gate), the one that starts "One scoped exception to that hook rule".

> One scoped exception to that hook rule (owner decisions, 05/11/2026, 15/12/2026 and 16/12/2026; design in `docs/specs/release-0.1.8.md`, package 7, `docs/specs/auto-gate-start-of-work.md` and `docs/specs/route-evidence.md`): the opt-in auto gate denies each file write by a file tool on a branch when Delegation mode is `auto`, the user opted in during setup and no current decision permits the write on that branch, up to the cap below. A keep opens file writes and Bash starts. A handoff opens only the starts for the host, and its file writes then need a keep. A subagent, identified by a non-empty string `agent_id`, can write after a handoff and shares the denial count when there is no decision. The repository is the common Git folder of the checkout that holds the edited file for a file tool, so linked worktrees share it, and the branch is the one its `HEAD` names; to find them it reads only the `.git` file of a linked worktree, `commondir` and `HEAD`, each at most 1 KiB, and stores neither path nor branch name, only digests in a file name. It reads the file tool's target path in memory only to resolve the checkout, never stores, logs or sends it, and never reads the file's content. A resolved target in `.finolabs/briefs/`, `.finolabs/notes/` or `.finolabs/logs/` of its checkout makes no decision. With the same opt-in, lifetime and state, it also denies each Bash call that, read lexically, starts a branch or a worktree (owner decisions, 08/12/2026 and 13/12/2026; design in `docs/specs/auto-gate-start-of-work.md`): `git worktree add` with a path, `git switch` with `-c`, `-C` or `--create` and a branch name, or `git checkout` with `-b` or `-B` and a branch name, each with only the options the spec lists, and with any number of `-C <path>` before the verb; such a call is claimed for the new branch when the command names it with a literal word, and is no decision otherwise. It reads the command line by line and link by link (`&&`, `||`, `;`, `|`), ignoring redirections, comments and the bodies of here-documents, so a start of work beside other commands counts. It makes no decision on a link it cannot classify with certainty (aliases, `eval`, `sh -c`, subshells, loops and other compound commands, a git verb or option that comes from a variable or a substitution, a help form such as `-h` or `--help`, an option the spec does not list or whose position it cannot place), and such a link does not hide a start of work in another link. A variable or a substitution in a path or start-point argument does not stop the reading, because nothing is expanded or run. It never tries to find file writes inside a shell command. It reads the command in memory only, and never stores, logs or sends it. A branch gets up to three denials in 14 days from the first denial, shared by file tools and Bash; `ledger.py start --kind implement` and an allowed `record.py keep` record the decision for the branch of their checkout or the branch they name. The latest recorded decision governs for 14 days from recording and starts a new denial count. After three denials, each matching call that still lacks the required decision goes through normal permissions and gets the notice `Auto gate: No keep or handoff decision recorded for this branch after three denials.` For a host write after a handoff the notice is `Auto gate: Three denials. No keep recorded after the handoff for this branch.` It acts on the Delegation mode of the canonical machine settings only (the environment may only turn the gate off), and for Bash starts it acts on the repository that holds the hook's working folder, whatever the command changes to. It makes no decision on a detached or unreadable `HEAD` and in worker mode. Because its Bash matcher hands every Bash call to the hook before any check, the hook is launched as the run-name gate is: the script named by its absolute path under `${CLAUDE_PLUGIN_ROOT}`, run by an interpreter from a fixed list of absolute paths, never looked up through `PATH`, in the host's exec form where it is supported, and the script decides nothing unless its own real path lies inside the plugin root. It allows on every other path and silently on any error, never blocks a session start, a stop or a read, and `FNL_AUTO_GATE=off` removes it. No hook other than the scoped exceptions that say they may deny blocks. `merge_check.py` names, in one `note` line that changes no verdict or exit code, the agent commits of a pull request that no dispatch range or keep line of the local ledger ties (advisory). No code for this change lands before this rule is merged.

Scope carried forward from the per-branch design:
1. Bucket: (common Git folder, branch) instead of the nearest `.git` entry; the reads of `.git`, `commondir` and `HEAD` are new.
2. Lifetime and cap: 14 days per branch, with up to three denials shared by file tools and Bash.
3. A Bash start of work counts for the literal new branch. A branch name from a variable or substitution produces no decision.
4. Who records a decision, and `--branch`, are stated.
5. No decision on a detached `HEAD` and in worker mode.
6. The merge note is stated as advisory.

## Units

1. **Rule and privacy** (docs, owner approval first): `CLAUDE.md` bullet, `PRIVACY.md` auto gate and ledger sections, this spec's status. Test: `tests/test_spec_status.py`, `check-references.py`.
2. **Records**: `ledger.py start` `head0` and `--branch`; `record.py keep` `--branch`, `--missing`, the keep line (every shared copy identical); `load()` skips `keep`. Tests: `tests/test_ledger.py`, the `record.py` tests, the copy check.
3. **Gate per branch**: `scripts/auto_gate.py` (key, lifetime, cap, retirement), `scripts/auto_gate_hook.py` (branch read, literal branch claim, worker mode). Tests: `tests/test_auto_gate.py`, `tests/test_auto_gate_hook.py`. A synthetic hook on headless Claude Code 2.1.346 delivered context without a permission decision on 16/12/2026. The synthetic worktree tests exercise the branch and cap behavior.
4. **Merge note**: `merge_check.py` route evidence note. Tests: `tests/test_merge_check.py` with the fixture.
5. **Docs that describe the product**: `route.md`, `keep-receipt.md`, `delegation-mode.md` enforcer line, `help` pages, `setup` `check.md`, `upgrades.json` (old 8-hour state files expire unused), `README.md` where it states the window.

## Acceptance criteria

1. Two branches of one repository each get three denials before later calls proceed with the fixed notice. Linked worktrees on one branch share its count. Concurrent calls use the same cap.
2. `ledger.py start --kind implement --branch x --checkout p` before `git worktree add -b x p` allows creation and subagent writes. The host write gets the handoff denial until a keep is recorded or the cap is reached. A passing receipt for the new checkout permits acceptance.
3. `record.py keep` writes the decision for its branch and one keep line with exactly the Part B fields; a refused keep writes neither.
4. `needs-context` without `--missing`, or `--missing` with another reason, exits 2 and writes nothing; an unknown word is a usage error.
5. Detached `HEAD`, worker mode, a missing `commondir`, an oversized `HEAD` and a symlinked `.git` each make no decision.
6. State older than 14 days is ignored and retired; a repository key never holds more than 256 files.
7. `merge_check.py` prints the route evidence note for an untied trailer commit, nothing when all are tied, the "not checked" note on a broken ledger, and the same verdict and exit code in every case.
8. No written file holds command text, a branch name or a path; the metrics `kept` event is unchanged.

## Decisions

The owner approved D1 to D6 as recommended on 15/12/2026.

- **D1. Lifetime of a branch decision.** Recommend 14 days. Shorter repeats prompts on long branches; "while the branch exists" would need ref reads the hook avoids.
- **D2. A keep's reach.** Recommend: a keep covers every later agent commit on its branch, so a session keeps one decision per branch. The alternative, one keep per task with a task label, adds a field and more prompts.
- **D3. Small work.** Recommend: accept `brief-costs-more` for `--tasks 1 --level 1` against any route, and measure it through point 2.
- **D4. Free text for `needs-context`.** Recommend none. If the owner wants one, at most 200 characters in the ledger line only, never in metrics, with the `PRIVACY.md` ledger text naming it.
- **D5. Metrics.** Recommend no new metrics field now; the ledger line is enough for the four-week measure.
- **D6. Blocking.** Not proposed here; decide after the measure in Part C.

The [0.4.2 follow-up](auto-gate-start-of-work.md#follow-up-for-042) covers blocking on untied commits after a handoff, once the route evidence check handles more than 2,000 ledger records and its false-positive rate is measured.
