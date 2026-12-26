# finolabs-vibecode

Agent context for contributing to this repository. User-facing documentation is in `README.md`.

## What this repository is

One plugin with a skill set that gives AI coding agents a single engineering practice: routing of coding work, agent delegation, session hygiene, versioning, commit messages, code and security review gates, verification, and open source readiness. It also carries optional, consent-based usage metrics (hooks that record metadata only). It ships to Claude Code (`.claude-plugin/plugin.json`), Codex (`.codex-plugin/plugin.json`) and Antigravity (`.antigravity-plugin/plugin.json`) from one `skills/` folder. Keep each host's manifest in its own folder: a root `plugin.json` would be read by both Codex and Antigravity, whose schemas conflict.

## Conventions

- Every rule a skill states names its enforcer: a host setting, a hook, the review gate, or agent judgment. A rule enforced only by agent judgment is marked advisory and never promised as automatic.
- Compose before you build. Before adding a capability, look for a native host command or a trusted published skill that already does it: a known organization or author, an OSI license, active maintenance, readable instructions, no hidden network or credential behavior. Point to it by name with its source and install command, keep a fallback in our skill that holds the same quality bar without it, and credit it in the README. Our skills own routing, depth, delegation, gates and conventions.
- Skill and agent names, and install names in examples: read `docs/rules/conventions.md` before you name or rename one.
- Each skill folder is self-contained, so it works when installed alone through skills.sh: nothing in it points outside its own folder. A file two skills need is copied into both (CI checks the copies match); a skill that needs another names it as a dependency.
- Each skill stays focused, with a trigger-rich `description` that leads with what the skill does and lists the distinct cases that should fire it. Disclose reference material into `references/` and executable helpers into `scripts/`.
- Host-specific facts (paths, commands, shims, allow-rules) belong in the host config described by `delegate`, never in skill bodies.
- Content is generic: no organization, customer or personal names, and no machine paths. Examples use synthetic names.
- All content is English.
- Hooks, network calls and the programs the plugin runs: read `docs/rules/exceptions.md` before you change one, its script or its setup question.
- The plugin's own data and config live under the data root, `~/.finolabs/vibecode/` by default, which only `setup` changes (see `README.md`); a skill never hard-codes another location.

## Reviews

Pull requests follow `review-gate` "Pull requests"; reviewers may post their review comments on them. Read `docs/rules/reviews.md` before you open, review or merge a pull request.

## Versions

`.claude-plugin/plugin.json` is the single source of truth for the version; `.codex-plugin/plugin.json` and `.antigravity-plugin/plugin.json` must match it. Follow `skills/versioning/SKILL.md` for bumps, the changelog and tags. Record every change to the public surface under `Unreleased` in `CHANGELOG.md`.

Read `docs/rules/conventions.md` before a change to what a user sees or does, before a change to a diagram, and before a release (`scripts/drift_check.py`).

Diagram sources: static

## Checks before committing

- `claude plugin validate .` passes.
- A changed `description` gets a trigger check: a representative prompt fires the skill, and an unrelated prompt does not.
- `skills/open-source-review/SKILL.md` stays green for this repository.
- `python3 scripts/select_tests.py --base origin/main` lists the test modules the change touches (it prints them two per command and sees tracked files changed since the merge base, not untracked files); run them, at most two per command, and `python3 scripts/check-references.py .` passes; a `no test names: <path>` line means no test covers that file, so say so instead of reporting it as tested. While fixing, rerun only the failing test class, or the classes `select_tests.py` suggests; run the listed modules once when the fix is done (advisory, agent judgment). The full suite (`python3 -m unittest discover -s tests`) runs when every unit of a version is merged ("Version flow"), and in CI on a pull request into `main`.
- Before a pull request is marked ready, list its related places as `docs/rules/conventions.md` says.

## Commits

Follow `skills/commit-messages/SKILL.md`: atomic commits, imperative subject lines, no secrets, env files or generated output.

## Agent skills

This repository uses the finolabs-vibecode skills. Routing on: use `coding-router`. Pull requests follow `review-gate` "Pull requests"; reviewers may post code, security, docs and UI reviews. The review kinds a pull request needs follow its content (`merge_check.py --kinds`). Help: `/finolabs-vibecode:help` (Codex `$help`).
