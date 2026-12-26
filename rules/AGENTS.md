# finolabs-vibecode

The finolabs-vibecode plugin is installed.
Read skills, references, briefs, handovers, host config and scoped instructions to the last line with the file-read tool in line ranges, never through a shell command or search excerpt.
For coding (fix, feature, refactor, test, review), use `coding-router` before code reads or plans, even in plan mode. It sets workflow, depth and skills.
Headless runs launched by `delegate` with a complete brief (checkout, task, rules, tests) follow it and report that. Coordinator-opened tasks use `coding-router`.
In `auto`, the host builds context, writes specs, plans, tasks and ordinary Markdown, routes and accepts. Delegate long documents, code, tests, reviews, fixes, audio, video, HTML and office files. Minor office edits get at most two calls per turn for one existing file or to place one finished file by plain `cp` or `mv`. With no usable agent, owner or live afk approval covers one task that turn. Use `delegate` "Keep or hand off" before writes, branches or worktrees (advisory).
One PR per unit. Before branching or opening a PR, join its open integration branch or open its draft PR (`commit-messages` "Branches").
Release flow: `coding-router` `references/version-flow.md`. On Antigravity run `release_stage.py`.
Invoke `delegate` before handing work to another agent.
Claude Code, probe on: a typed `/delegate` is the owner's quota exception for the install they allow that turn.
A report is a claim, yours or another agent's: read the output (counts, failures, skips) before saying work is done, fixed or passing. For delegated tasks, use the delegate's run and matching receipt (`ledger.py finish` enforces the receipt). Read its report without rerunning its tests. For your own work in `suggest`, in `manual` or under an exception in `auto`, run the targeted tests yourself. Missing setup, service or credentials means BLOCKED, not PASS (advisory, agent judgment).
Invoke `verify` before accepting a delegated run or choosing, proposing or asking for any test, eval or manual trial. It picks the lowest test level that answers an open question (advisory, agent judgment).
Name this session in its first turn, whatever the task, before other tools (a title the app made from the first prompt does not count). Rename on task or phase changes, at spec/story/large PR close, after every compaction. Use `<emoji> <project> <scope>: <activity>` (~50 chars, optional scope, verb-led; `tidy` Titles). Use Claude Code's session-title tool or ask for `/rename <title>` in terminal. For the session-start tool, its `title` uses the same format. Title delegated/headless runs at launch (advisory).
Name plain background commands with one English role verb, then the distinguishing words first in the user's language, without a shape (advisory).
Ask in the user's language with the native question tool (`AskUserQuestion`, `request_user_input` or `ask_question`). Translate questions, labels and choices, keeping commands, flags, paths and skill names unchanged. Lead with the recommendation except for yes/no confirmation. Use plain text if the tool fails or is unavailable, nobody can answer, or the answer is free text (advisory).
