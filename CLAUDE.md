# finolabs-vibecode

Agent context for contributing to this repository. User-facing documentation is in `README.md`.

## What this repository is

One plugin with a skill set that gives AI coding agents a single engineering practice: routing of coding work, agent delegation, session hygiene, versioning, commit messages, code and security review gates, verification, and open source readiness. It also carries optional, consent-based usage metrics (hooks that record metadata only). It ships to Claude Code (`.claude-plugin/plugin.json`), Codex (`.codex-plugin/plugin.json`) and Antigravity (`.antigravity-plugin/plugin.json`) from one `skills/` folder. Keep each host's manifest in its own folder: a root `plugin.json` would be read by both Codex and Antigravity, whose schemas conflict.

Words used below:

- **Host**: the program an agent runs in: Claude Code, Codex or Antigravity. Some full rules also call the coordinator "the host".
- **Coordinator**: the agent session that plans the work, hands it to other agents and accepts the result.
- **Family**: the line of models an agent runs on, such as Claude or Codex.
- **Ledger**: the local record of every run handed to another agent, written by `ledger.py`.
- **Away lease**: the time-limited permission the owner starts with `/afk` for agents to work alone.

The longer rules have their full text in `docs/rules/`, which governs. Each pointer below says when to read it.

## Conventions

- Every rule a skill states names its enforcer: a host setting, a hook, the review gate, or agent judgment. A rule enforced only by agent judgment is marked advisory and never promised as automatic.
- Compose before you build. Before adding a capability, look for a native host command or a trusted published skill that already does it: a known organization or author, an OSI license, active maintenance, readable instructions, no hidden network or credential behavior. Point to it by name with its source and install command, keep a fallback in our skill that holds the same quality bar without it, and credit it in the README. Our skills own routing, depth, delegation, gates and conventions.
- Every skill lives in `skills/<name>/SKILL.md`, and the folder name equals the `name` field. Skill and agent names carry no prefix, no `skills/fnl-*` folder ships, and skills refer to each other by their current names. The `fnl-review` and `fnl-router` markers keep their names. Before you name, rename or retire one, read [Skill and agent names](docs/rules/conventions.md#skill-and-agent-names).
- Each skill folder is self-contained, so it works when installed alone through skills.sh: nothing in it points outside its own folder. A file two skills need is copied into both (CI checks the copies match); a skill that needs another names it as a dependency.
- Each skill stays focused, with a trigger-rich `description` that leads with what the skill does and lists the distinct cases that should fire it. Disclose reference material into `references/` and executable helpers into `scripts/`.
- Host-specific facts (paths, commands, shims, allow-rules) belong in the host config described by `delegate`, never in skill bodies.
- Content is generic: no organization, customer or personal names, and no machine paths. Examples use synthetic names.
- Install names in examples, tests and specs are made up, such as `claudealt` or `codexalt`. A real user's install name never appears ([Install names](docs/rules/conventions.md#install-names); enforcer: `check-references.py`).
- All content is English.
- The plugin's own data and config live under the data root, `~/.finolabs/vibecode/` by default, which only `setup` changes (see `README.md`); a skill never hard-codes another location.

## Hooks, network calls and local programs

- Usage metrics hold metadata only and stay off until the user consents. A new event field goes through `SCHEMA` in `scripts/fnl_metrics.py` and `docs/specs/usage-metrics.md`, never carries prompt, code, command text or paths, and updates `PRIVACY.md`.
- A hook never blocks a session: it exits 0, and on an error it does nothing. Only the features marked "Yes" below may deny or stop work, each only in the cases its rule names.
- The update check is the one network call the plugin makes on its own initiative. The quota probe and the context probe run the user's own programs, which contact their providers.
- The plugin calls no outside service for a judgment. Before you change `judge.py` or a step that asks a model for a verdict, read [Judge calls](docs/rules/exceptions.md#judge-calls).
- A new hook that may deny, a new network call or a new kind of local program needs its own rule in `docs/rules/exceptions.md`, approved by the owner. No code for it lands before that rule is merged. Rule and code may land together when the owner approves the rule text before the pull request is marked ready.
- Opt-ins and consents count only from the user's canonical machine settings. A missing or invalid setting means off. Before you change how one is read, read [Canonical machine settings](docs/rules/exceptions.md#canonical-machine-settings).
- In `setup`, one yes to the Default screen covers only what that screen lists, and never usage metrics. Before you change that screen or a consent question, read [One yes for the Default setup](docs/rules/exceptions.md#one-yes-for-the-default-setup).

Before you change one of these features, its script or its setup question, read its rule:

| Feature, linked to its rule | May it deny or stop work? | Off switch |
| --- | --- | --- |
| [Auto gate](docs/rules/exceptions.md#auto-gate) | Yes: file writes, branch starts and skill calls its rule does not allow the coordinator or a subagent | `FNL_AUTO_GATE=off` |
| [Compaction stop](docs/rules/exceptions.md#compaction-stop) | Yes: ends one user turn on Antigravity before the model runs | `FNL_COMPACT_STOP=off` |
| [Heavy-job gate](docs/rules/exceptions.md#heavy-job-gate) | Yes: a listed heavy command run without `heavy_run.py` | `FNL_HEAVY_GATE=off` |
| [Away question gate](docs/rules/exceptions.md#away-question-gate) | Yes: one question to the user during an away lease | `FNL_AWAY_GATE=off` |
| [afk stop hook](docs/rules/exceptions.md#afk-stop-hook) | Yes: the end of a turn during an away lease, at most once in a row | `FNL_AFK_STOP=off` |
| [afk permission hook](docs/rules/exceptions.md#afk-permission-hook) | Yes: permission requests during an away lease | `FNL_AFK_PERMIT=off` |
| [Run-name gate](docs/rules/exceptions.md#run-name-gate) | Yes: a delegated run started under a wrong name | `FNL_RUN_NAME_GATE=off` |
| [Load guard](docs/rules/exceptions.md#load-guard) | Yes: stops a delegated run that overloads the machine | `FNL_LOAD_GUARD=off` |
| [Shared sandbox](docs/rules/exceptions.md#shared-sandbox) | Yes: refuses a delegated run it covers but cannot wrap | `FNL_SHARED_SANDBOX=off` |
| [Quota probe](docs/rules/exceptions.md#quota-probe) | Its hooks: no. Routing and `ledger.py start` refuse an install without a fresh reading | `FNL_QUOTA_PROBE=off` |
| [Update check](docs/rules/exceptions.md#update-check) | No | `FNL_UPDATE_CHECK=off` |
| [Context probe](docs/rules/exceptions.md#context-probe) | No | `FNL_CONTEXT_PROBE=off` |
| [Compaction nudge](docs/rules/exceptions.md#compaction-nudge) | No | `FNL_COMPACT_NUDGE=off` |
| [afk overlay](docs/rules/exceptions.md#afk-overlay) | No | `FNL_AFK_OVERLAY=off` |
| [Output hook](docs/rules/exceptions.md#output-hook) | No: it shortens what the model sees of a tool output | `FNL_OUTPUT_CUT=off` |
| [Session title hook](docs/rules/exceptions.md#session-title-hook) | No | `FNL_SESSION_TITLE=off` |

## Reviews

Pull requests follow `review-gate` "Pull requests"; reviewers may post their review comments on them. The steps are in order. Read the linked rule before its step.

1. **Plan the pull request.** One spec, or one pillar of a release, is one pull request with one integration branch and one writing family. It opens as a draft before the first task and is marked ready when every task has landed. Rule: [One pull request per spec](docs/rules/reviews.md#one-pull-request-per-spec).
2. **Merge units into the release branch.** While a release branch `dev/vX.Y.Z` is open, agents may work in any number of parallel worktrees and pull requests. A pull request into the release branch gets no review and no test run of its own. Its writer runs the tests of the change once while building it, and the pull request merges, without asking the owner, on a clean merge and a passed build or syntax check. `Unit review level: Large` in a pull request body, on the owner's request, brings its review forward. A repository with `Unit reviews: full` in its agent context file at the base commit keeps a review for each pull request. Rule: [Grouped units](docs/rules/reviews.md#grouped-units).
3. **Check the version once.** When every unit is merged, run the full suite with its end-to-end tests, then one review pass, code and security together, over every commit. A fix after that gets a review and a test run of the fix only. Once every fix is merged, the full suite runs once more at the final head before `main`. A hotfix, a release of one unit, or work without a release branch gets its reviews and tests on the pull request into the default branch. Rule: [Version flow](docs/rules/reviews.md#version-flow).
4. **Find the review kinds.** `merge_check.py --kinds` prints the least a pull request needs, from its changed files. An agent may add a kind, never remove one. Exact file classes: [Review kinds](docs/rules/reviews.md#review-kinds).

   | The pull request changes | Reviews it needs |
   | --- | --- |
   | Only documents: Markdown, specs, help, raster images | docs |
   | A script, hook, manifest or instruction file (`SKILL.md`, `CLAUDE.md`, `AGENTS.md`, `rules/`, agent definitions) or any other file, also one that cannot be classified | code and security |
   | A UI file, such as `.tsx`, `.html` or `.css` | also ui |
   | Diagram sources, `docs/diagrams/*.html` | docs and ui |
   | Only version numbers in the plugin manifests, or only release tags and descriptions in a plugin catalog | docs |

5. **Choose the reviewer.** `review_route.py` picks it. A review counts when its family wrote none of the change and the ledger proves it: bind the head with `ledger.py bind-head`, and give every non-merge commit a `Co-Authored-By` trailer that names its writer's family. Rules: [Independence](docs/rules/reviews.md#independence) and [Routing follows the review roles](docs/rules/reviews.md#routing-follows-the-review-roles).
6. **When no other family can review,** read these before you route: [Higher-model exception](docs/rules/reviews.md#higher-model-exception) (a stronger model of an author family), [Host subagent review](docs/rules/reviews.md#host-subagent-review) (a subagent of the coordinator), [Same-family security fallback](docs/rules/reviews.md#same-family-security-fallback) (security reviews only) and [Owner exceptions](docs/rules/reviews.md#owner-exceptions) (the owner waits or grants one).
7. **Post the review.** The family that wrote a review posts it with `post_review.py`. Nobody posts for another family. Rule: [Reviewers post their own reviews](docs/rules/reviews.md#reviewers-post-their-own-reviews).
8. **Fix and review again.** A later round of the same kind can block only on Critical and High findings when `review_route.py` finds a baseline; otherwise it is a whole review. Before a second round, read [Review rounds](docs/rules/reviews.md#review-rounds). After merging the base branch into a reviewed pull request, read [Review carry](docs/rules/reviews.md#review-carry): the review may still count.
9. **Merge.** A merge waits for the owner's go, except under step 2 or where the owner turned auto-merge on. Auto-merge covers the release pull request too; the tag and the publication still wait for the owner. Before you use auto-merge, read [Auto-merge](docs/rules/reviews.md#auto-merge). Under a live away lease, use the afk merge gate.

## Versions

`.claude-plugin/plugin.json` is the single source of truth for the version; `.codex-plugin/plugin.json` and `.antigravity-plugin/plugin.json` must match it. Follow `skills/versioning/SKILL.md` for bumps, the changelog and tags. Record every change to the public surface under `Unreleased` in `CHANGELOG.md`.

A pull request that changes what a user sees or does updates, in the same pull request, each of these that it touches: `README.md`, the pages under `skills/help/references/`, `skills/setup/references/check.md`, `skills/update/references/upgrades.json`, `PRIVACY.md` and `docs/how-it-compares.md`. Before such a change or a release, read [Docs that describe the product](docs/rules/conventions.md#docs-that-describe-the-product): `scripts/drift_check.py` checks the release record against that list.

A feature pull request leaves `docs/diagrams/` and the diagram images in `assets/` unchanged and notes an outdated diagram in the release record. One pull request updates them before the tag. Before you edit a diagram, or when a feature makes one wrong, read [Diagrams that describe the product](docs/rules/conventions.md#diagrams-that-describe-the-product).

Diagram sources: static

## Checks before committing

- `claude plugin validate .` passes.
- A changed `description` gets a trigger check: a representative prompt fires the skill, and an unrelated prompt does not.
- `skills/open-source-review/SKILL.md` stays green for this repository.
- `python3 scripts/select_tests.py --base origin/main` lists the test modules the change touches (it prints them two per command and sees tracked files changed since the merge base, not untracked files); run them, at most two per command, and `python3 scripts/check-references.py .` passes; a `no test names: <path>` line means no test covers that file, so say so instead of reporting it as tested. While fixing, rerun only the failing test class, or the classes `select_tests.py` suggests; run the listed modules once when the fix is done (advisory, agent judgment). The full suite (`python3 -m unittest discover -s tests`) runs when every unit of a version is merged ("Version flow"), and in CI on a pull request into `main`.
- Before a pull request that changes a skill, hook, script or rule is marked ready, run `python3 scripts/related_places.py --base <base> --words '<the words of the changed rule>'`. The pull request body names each place it lists as changed, or as checked with the reason (advisory; [Related places](docs/rules/conventions.md#related-places)).

## Commits

Follow `skills/commit-messages/SKILL.md`: atomic commits, imperative subject lines, no secrets, env files or generated output.

## Agent skills

This repository uses the finolabs-vibecode skills. Routing on: use `coding-router`. Pull requests follow `review-gate` "Pull requests"; reviewers may post code, security, docs and UI reviews. The review kinds a pull request needs follow its content (`merge_check.py --kinds`). Help: `/finolabs-vibecode:help` (Codex `$help`).
