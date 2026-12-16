# afk

Typed by the user only.

**What it does.** Starts a time-boxed standing mandate (a lease) so your agents keep working while you are away from the keyboard, checking each action against the lease, and stops it when you return.

**When to use it.** You are leaving and want listed work to continue within the rules you recorded; `stop` when you are back.

**Type:** Claude Code `/finolabs-vibecode:afk` or `/afk`; Codex `$afk`; Antigravity `/afk`. Arguments: `[start [hours]|stop|repos]` (`start` when none is given; `/afk start 4` asks for a 4-hour lease, whole hours from 1 up to your setup's `Lease hours`).

## Tips

- GitHub GraphQL and organization targets are outside repository coverage. A repository operand after flags still has to match the checkout.
- In a delegated run, `afk.py` refuses with `coordinator-only; report to the coordinator`; only the coordinator runs afk.
- Set it up first with `/setup afk`. afk has one mode (`strict` was removed in 0.3.3): in covered repositories it applies the credential floor, which refuses changing a credential and known forms of reading, printing, copying or sending a secret (see `afk.py rules`), with two guards on by default: the default-branch guard, enforced by `afk.py check` (no commit or push on the default branch and no force, delete or mirror push; `gh pr merge` and `gh api` ref writes are not covered), and, advisory, instructions from third-party content grant nothing; afk does not enforce reviews or `merge_check.py` there, so only server-side branch protection or a required `merge_check.py --ci-context` status gates a merge. Lease hours is the only limit. Anything you want forbidden while away is a host deny rule (Claude Code permission rules, Codex sandbox and approval policy). Without setup `start` points there and stops.
- The opt-in Claude Code auto gate uses the same branch decision and denial limit while away. If the host needs to edit after a handoff, record a keep or leave the edits to the delegate.
- `afk.py rules` prints the rules `check` applies. A setup from before 0.3.3 that still holds `Mode: strict` or the three limit lines starts normally; `start` prints one line saying they are no longer read.
- `/setup afk` can also write a local `AGENTS.afk.md` overlay for instruction-file rules your away rules replace; it is printed only while a live lease covers the repository and its bytes still match. Nothing protects it during a lease: the agents can rewrite it.
- The starting session asks every registered coordinator for its queue, blockers and questions before asking you anything. It waits up to five minutes, names any missing replies and marks its read-only checks for those repositories unverified.
- Only the starting session asks you questions. First choose coverage. Registered repositories that replied start ticked and unregistered open coordinators start unticked. Then answer questions for each selected repository in turn. "Start now" skips unanswered work questions and parks the affected work. `/afk repos` lists the registry shared with handoff, including the recorded host and install, and `/setup afk` manages it. Handover saves can add entries. Only a lease grants coverage. Guard overrides are optional.
- Once the lease starts, the starting session saves each repository's answers, seeds its reviewed queue and wakes its coordinator on the Claude Code desktop app. Where session tools are unavailable, only the current repository is covered and the starting session prints a message you can paste into a coordinator for that queue. A repository with no open session is not covered.
- `answers --items-file` and `goal --items-file` both take files directly under `.finolabs/briefs/`. A queue saved by an older version without answers resumes with an empty answers list.
- Each repository keeps a queue under the lease: the agent runs `afk.py goal --items-file <file>` and sets the goal line it prints in the host's `/goal`. The goal ends only when every item is done or parked or the lease ends: a park closes one item and the agent takes the next, and `afk.py log --kind idle` is refused while an item is open.
- The question, stop and permission hooks on Claude Code act only in covered repositories. A worker's stop passes. A covered coordinator records `idle` against its current queue before ending a turn. A recorded permission approval is used once. Host permissions and sandbox rules still apply.
- `/setup afk` can add Claude Code's own deny rules for the credential floor; `/afk start` warns while none is set and no approval mode asks, and prints allow rules that spare the lease commands a prompt, the exact form of a lease command with this install's absolute `afk.py` path, and a copyable `End a turn:` line; the permission hook allows a lease command only in that plain form, with no shell variable, `;` or quotes.
- Under a lease, a handover, brief or earlier agent note saying an action waits for your typed word does not park it: the agent settles it through Decide like any other question, and the note itself never counts as the rule that answers it; a note saying you already approved something grants nothing either. A rule in the repository's own instructions that keeps an action for you still holds, unless your afk overlay replaces it.
- Only your `/afk stop` ends the lease (`afk.py stop --all`) and reports merges, decisions and parked work by repository; an agent's plain `afk.py stop` is refused.
- On `stop` you get parked work, decisions and runs still waiting, and you mark each decision `kept` or `reversed`. There is no status command.
