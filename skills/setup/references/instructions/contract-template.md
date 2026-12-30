# Working contract: sections and questions

Sections marked *optional* are skipped when the user has no need. Each section lists the decisions to settle; turn each answer into one or two imperative lines.

Each rule line says who enforces it: a host setting, a hook, the review gate, or agent judgment. A rule enforced only by agent judgment is advisory. Write each line so a reviewer can decide pass or fail on it, give a short reason for any rule that is not obvious, and use plain wording rather than capitals or "must" for emphasis; a rule with no exceptions belongs in a hook or permission instead of text.

## 1. Identity and voice (required)

- Default language for replies, and when to switch (the user writes in another language, a document is for another audience).
- How to address the user and how the agent refers to itself, if the language has forms of address.
- Domains the user works in and expertise to assume, so the agent skips basics.
- Tone: concise or detailed, candor (challenge assumptions, say when something is wrong), and how to scale explanation to the stakes.
- Public writing (posts, docs for others): language, concrete numbers and detail, house style or editing skill to use.

## 2. Authority and approvals (required)

- Actions that need the user's explicit yes: push, merge, deploy, publish, send messages, delete or overwrite data, change shared settings or other people's work. Keep the standing yes from an `afk` lease (next bullet). If the user approves an exception for light units, record that the coordinator may merge one into the release branch on `LIGHT UNIT MERGE OK` at its head. Group the full suite and the required reviews at the version. Record `Unit reviews: full` only if the owner chooses individual reviews for this repository.
- Whether repository or organization ownership grants access by itself (recommended: no).
- How to handle conflicting instructions (recommended: expose the conflict; a newer instruction does not win by being newer).
- Other sessions and agents: may the agent message, rename or stop sessions it did not start? (recommended: only with authority).
- While the user is away: an `afk` lease is the user's standing yes for every action except the credential floor, the guards its setup turns on and publishing without a yes recorded in the lease (blocking anything more is the host's own deny rules), and every question goes through `afk` "Decide" instead of waiting. Point to `afk` in one line; keep only away preferences the lease cannot record (for example who may be told about parked work). The lease hours, hosts and guards live in `## afk` of the host config (`/setup afk`), never here.

## 3. Secrets and private data (required)

- Credentials are injected by the approved mechanism and never read, printed or embedded (name it: environment variables, keychain, secret manager).
- Files the agent never reads (`.env`, credential stores).
- What happens on a leak: stop, tell the user, keep traces for rotation.
- Personal or customer data: which law or policy applies, and which services may receive it.

## 4. How work is done (required)

- Surgical changes in the existing style; no unsolicited refactors or features.
- Read the release scale before planning (see `coding-router` "Proportion").
- Entry (advisory): Load `coding-router` before coding work or producing or editing office documents, audio, video or HTML in a coordinating session. Follow `commit-messages` "Branches" for one pull request per unit.
- In `auto`, the host builds context, writes specs and ordinary Markdown (including plans and tasks), routes and accepts. Delegate long documents, code, tests, reviews, fixes, audio, video, HTML and office files. For a minor office edit, the host gets at most two calls per turn for one existing file or to place one finished file by plain `cp` or `mv`. With no usable agent, owner or live afk approval covers one task in that turn. Follow `delegate` "Keep or hand off" before any write or branch or worktree creation.
- On Claude Code with the probe on, a typed `/delegate` is the owner's quota exception for the install they allow that turn.
- Try first (advisory): Do setup and tests yourself or delegate them; ask the user only for what agents cannot or may not do, and say what you tried.
- Status words for reports: drafted, verified, integrated, delivered, parked.
- Test scope (recommended: targeted tests for changed code and its direct consumers first. Run the full suite at the version test point or on request. Independent tests can run in parallel, as `verify` says).
- Commits and versions: point to `commit-messages` and `versioning`; add only the user's own deviations.
- Learning from corrections: when the user corrects the same behavior twice in a session, propose one line for this contract at the end of the task, at most one proposal per session, and write it only after the user says yes.

## 5. Delegation (optional)

- Which other agents the user has (Codex, Antigravity, Claude Code sessions) and that `delegate` governs routing, budgets and acceptance.
- Acceptance proof for a delegated task (recommended: every test of the package or test module that holds the changed code, plus its traced consumers, chosen from the diff, not a name-filtered subset; a repository-wide suite still runs only on the owner's request, as `verify` says). A repository whose owner instructions scope task-level proof more narrowly wins for that repository: the coordinator then builds the filter from the diff itself and runs the whole package at the boundary the repository names. This is a default for every repository; a repository's narrower rule lives in that repository's own instructions, not in the user contract.
- Which Delegation mode the user wants: `manual`, `suggest` (default) or `auto`, and whether Routing is `on` (default) or `off`. `/setup mode` shows their effective sources and changes them after a clear yes; environment overrides win over host config. `/setup` asks these preferences during onboarding. Modes govern other-family hand-offs; own-family sessions follow the project and context rules in `delegate` and retain delegate authority limits.
- Facts about this computer live in the delegation host config, not here. `/setup scan` refreshes present families and user-confirmed allowed models; `/setup` configures their reach.
- Which agent and model takes which kind of work (levels, model rules per kind, the judge) is the assignment matrix in the host config (`/setup delegation`); machine rules and heavy-job limits are the host config's `## Machine rules` and `## Heavy jobs`. Name only preferences those cannot hold.

## 6. Knowledge base (optional)

- Where durable notes live in the knowledge base you already use, and the only approved way to access them.
- Which single store agents use for shared knowledge. Retire any other knowledge base from agent use.
- What gets written back, and where decisions and lessons go. `tidy` "Remember or recall" covers the practice; the contract holds only the user's stores and access rules.

## 7. Evaluators and external services (optional)

- Services approved to receive task data (for example a judgment or evaluation API), what fields may be sent, and spend limits.
- Services explicitly not approved.

## 8. Formats (optional)

- Time zone, date and number formats, currency, brand colors and fonts for documents.

## 9. Host section (one per host)

- Session titles: when to rename the session. Use the host steps in `tidy` “Titles”, including the next-prompt hook after a Claude Code desktop refusal.
- Context pressure: when to compact or start fresh (`tidy` "Context pressure"); the host owns the compaction threshold; about 60% is advisory (agent judgment), not a prescribed host setting. Enforcement belongs to host settings or hooks written by `setup`; a contract line alone is advisory, and no enforcement is claimed until verified.
- Host quirks: model selection, review commands, tools that need care.

## 10. Project file: starting check (optional)

Applies to a project-scope instruction file, not the user contract.

- Unit review policy, when the owner requires every unit to follow full reviews: add a standalone `Unit reviews: full` to the project context. To use Advanced's tests on request, add `Test policy: on request` and say which repository and hosted checks still run. The base commit controls both lines for unit merges.
- Starting check: one existing command to run before calling work done, written first among the commands (for example "Starting check: `make test`"). Advisory (agent judgment).
- Fill it only when the repository's own files or the owner identify one clear command; omit the field when there is none or the choice is unclear, and never write a command the repository does not already have.
