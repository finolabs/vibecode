# Grok delegate family

Status: draft; spec only, no code. Owner decision, 11/12/2026: add a fifth delegate family `grok` (the Grok Build CLI) in 0.4.1, spec first. Owner decision, 15/12/2026: decisions D1 to D12 in part H are approved as recommended. The `CLAUDE.md` text in part G is **not yet approved**.

## A. Why

Today the plugin delegates to four families: `claude`, `codex`, `antigravity` and `zcode`. Each family is a closed list in code: a tuple, a dict or a regex. Nothing generic exists, and nothing in the plugin names `grok`.

The Grok Build CLI (`grok`) is its own program, account and model family. It cannot be recorded as an install of an existing family, for three reasons:

- **Installs exist only inside a family.** The install grammars accept `claude<suffix>`, `codex<suffix>` and `zcode<suffix>` only (`assignments.py` `NAME`, `ledger.py` `INSTALL`).
- **The launch word decides the family.** `delegate_env.py` reads the family from the launch word and checks the model flag per family.
- **Review evidence is per family.** If `grok` ran as a `codex<suffix>` install, a Grok-written range would count as Codex for review independence, which is wrong.

So `grok` needs a fifth family. This spec copies the shape `zcode` was added with, then adds what Grok offers beyond ZCode: a model flag, an effort flag, a permission mode and its own sandbox.

## B. Goal and acceptance criteria

Goal: the user can assign `grok` levels and roles in the decision matrix. The coordinator can route tasks and reviews to it, and launch it headless through `delegate_env.py` with the same ledger, run-name, load-guard and sandbox rules as the other families. Every gap fails closed.

- **AC1. Family word.** `grok` is a family word wherever the four are listed: the settings schema, the decision matrix and the legacy assignment-matrix reader, the ledger, review configuration, parallel slots and metrics. 0.4.0 removed the process snapshot. A file that names `grok` stays valid. A file that names an unknown family stays invalid, as today.
- **AC2. Launch.**
  - `delegate_env.py --family grok -- <grok> …` accepts the launch form in part C.
  - The program check compares `argv[0]` with the executable recorded for the family.
  - The model flag `-m`/`--model` is checked against the ledger's model, and for a routed review `--reasoning-effort`/`--effort` against the selected effort (`review_effort`).
  - Permission and sandbox check (C2): after `sandbox_policy.prepare` and before spawn, a run carries exactly the wrapped profile when `prepare` returned a wrapper for that child, and exactly the unwrapped profile otherwise, whether or not the shared sandbox is on. Anything else is refused.
- **AC3. Result.** The coordinator decides the outcome from the JSON result in part C1 and records it with `ledger.py finish --outcome`, as for ZCode. No script parses the object (enforcer: agent judgment, advisory).
  - Success needs all of these: exit 0, `type` `result`, `subtype` `success`, `is_error` `false`, and `stopReason` `end_turn`.
  - Anything else is not a success. A refusal that otherwise looks successful is `needs-permission`. Any other `stopReason`, including `max_tokens`, `hook_blocked`, `hook_stopped` and an unknown one, is `error`.
- **AC4. Evidence.**
  - `--actual-model` takes the model the run reports (part C, `modelUsage`), never the model requested.
  - A reported id that the catalog places in the `grok` family gives evidence family `grok`. A missing report gives `unknown`, unless decision D6 marks the transport single-family.
  - Only an exact entry in `families.grok.models` places an id (`decision_matrix.catalog_family`); a matrix cell or the `id` regex does not. With D12's empty seed, every reported id gives `unknown`, so no `grok` review counts until the catalog lists its ids.
- **AC5. Review routing.**
  - `review_route.py` routes a review to `grok` in the `headless` form when a matrix line fits the kind and level, and only after the review proof in C2 exists for each enabled profile. Until then `grok` stays out of `FORMS`, so routing never picks it for a review.
  - A `grok` review counts as independent only under the existing Independence rule.
  - A range Grok wrote has no accepted co-author trailer, so it fails closed at merge (decision D1).
- **AC6. Quota.** `grok` has no quota probe in v1 (decision D2). Status reports it `unverified`, and routing never counts it as out of quota for lack of a reading.
- **AC7. Setup.**
  - `agent_scan.py` finds `grok` on `PATH` and records its version.
  - `/setup delegation` offers `grok` and writes its rows: in `settings.json`, the delegate environment, the agents inventory and a `grok` area with the executable, version and check date; in `decision-matrix.json`, its cells.
  - Check reports it.
- **AC8. Isolation from the coordinator's own config.** A `grok` delegate run does not load the user's Claude Code skills, MCP servers, hooks, rules or agents through Grok's compatibility switches (decision D3). Every `grok` run is refused until the disabling values are verified (part I).
- **AC9. Shared sandbox.**
  - While decision D4 is open, `grok` is not covered: like `zcode` today, it runs outside the shared sandbox.
  - A family without `PROVIDER_HOSTS` is not covered (`sandbox_policy.covers`), so its runs start outside the sandbox even while it is on. They pass the full C2 check (AC2), not only a refusal of bypass flags.
- **AC10. Docs.** The product docs listed in [CLAUDE.md](../../CLAUDE.md) "Versions" describe `grok`, and a new `skills/delegate/references/agents/grok.md` follows the shape of `zcode.md`.

## C. Headless launch form

Grok 1.0.106 offers everything a delegate run needs. The behaviour below was read from `grok --help` and from Grok's bundled user guide (headless mode, sandbox, permissions):

```
python3 -I <delegate skill>/scripts/delegate_env.py --family grok --dispatch-id <id> --hard-cap-minutes <minutes> -- \
  <grok> --prompt-file <brief> --output-format json \
  -m <model> --reasoning-effort <low|medium|high|xhigh|max> \
  --permission-mode <mode from D5> --cwd <worktree> --max-turns <n> \
  --no-auto-update --sandbox <profile from D4>
```

- **Prompt.** `--prompt-file` starts headless mode on its own (decision D7). `delegate_env.py` closes the child's stdin, so a bare `-p` that reads stdin cannot be used. `-p "<brief>"` also works, but Grok refuses a run when a word placed right after a flag names a Grok subcommand (`update`, `login`, …), unless the prompt follows `-p` directly or comes after `--`.
- **Approvals.** In headless mode a tool call that needs approval is refused unless an approve flag is passed. The refusal returns to the model, so the run can still exit 0.
- **Model and effort.** `-m` pins the model. `--reasoning-effort` (alias `--effort`) takes `none`, `minimal`, `low`, `medium`, `high`, `xhigh` and `max`; a model accepts only the levels its menu lists. Delegate runs use only the common scale `low` to `max`, which `ledger.py start --effort` records as is. `none` and `minimal` are native-only: no route picks them, and C2 refuses them. `grok models` lists the ids, which needs a login (part I).
- **Updates.** `--no-auto-update` turns off the update check for the run, so the program cannot change during a dispatch (decision D9).
- **Home folder.** `GROK_HOME` (default `~/.grok`) holds config, logins, sessions and logs. `GROK_LEADER_SOCKET` and `--leader-socket` name the leader socket. The run's home is pinned in C2.
- **Compatibility switches.** `GROK_CLAUDE_SKILLS_ENABLED`, `GROK_CLAUDE_MCPS_ENABLED`, `GROK_CLAUDE_HOOKS_ENABLED`, `GROK_CLAUDE_RULES_ENABLED` and `GROK_CLAUDE_AGENTS_ENABLED` govern reading Claude Code configuration.
- **Alternative transport.** `grok agent stdio` speaks ACP. It is out of scope for v1.

### C1. JSON fields the ledger reads

With `--output-format json`, stdout holds one object written after the run:

| Field | Use |
| --- | --- |
| `type` | must be `result` |
| `subtype` | `success`, or `error` (cancelled, turn limit, hook stop) and `error_max_structured_output_retries` |
| `is_error` | must be `false` |
| `stopReason` | **decides success**: `end_turn` only. A refusal or `max_tokens` still reports `subtype: success` and exits 0, so the exit code and `subtype` alone never prove success. `hook_blocked` and `hook_stopped` add `error`. New values may appear: an unknown one is not a success |
| `result` / `text` | the final answer (the same text) |
| `session_id` / `sessionId`, `request_id` / `requestId` | recorded as run identifiers |
| `num_turns`, `usage`, `modelUsage`, cost fields | spend; `modelUsage` supplies the reported model for `--actual-model` (AC4; its key shape is unverified, part I) |

Ledger outcomes, as in `zcode.md`. The coordinator reads the object and passes the outcome to `ledger.py finish --outcome` (`OUTCOMES`). Rows apply in this order; the first that fits wins:

| Result | Outcome |
| --- | --- |
| the wrapper's time limit or a signal | `timeout` |
| a provider error naming quota, rate limit or 429 | `quota` |
| an answer or stderr showing a refused tool call, even with every success predicate true | `needs-permission` (never granted on the user's behalf) |
| exit 0, `type` `result`, `subtype` `success`, `is_error` exactly `false`, `stopReason` `end_turn` | verify, then `accepted` or `rejected`; a new brief for rework is the coordinator's decision, not an outcome |
| anything else: another exit code, a missing object, another `type` or `subtype`, `is_error` not exactly `false`, any other `stopReason` | `error` |

### C2. Launch checks before spawn

`delegate_env.py` refuses a `grok` run before spawn unless all of these hold. It reads options with `sandbox_policy.values`, which takes both the split and the `=` spelling, and also any short or alias spelling `grok --help` lists at the recorded version (part I). Each setting is accepted in any one of those spellings when it appears exactly once with an allowed value.

The argument checks run in `validate_dispatch`. The permission and profile check runs last, after `sandbox_policy.prepare` and before spawn, because only then is it known whether this child is wrapped. The wrapped profile is allowed only when `prepare` returned a wrapper and the child is started with its prefix. When the shared sandbox is off or `grok` is not covered, only the unwrapped profile passes. When preparation is refused, the run is refused.

- **Permission and sandbox, unwrapped.** Exactly one `--permission-mode`, with the value D5 sets for the dispatch kind, and exactly one `--sandbox`, with `workspace` (D4). A missing value, a repeat, a second spelling or any approve flag (`--yolo`, `--always-approve`) is refused. A setting in Grok's config that could override these is part I; until it is ruled out, the run is refused.
- **Permission and sandbox, wrapped (U6).** The same, except `--sandbox disabled`; `--permission-mode bypassPermissions` only for a code task (G1).
- **Effort.** At most one effort setting, from `low` to `max`; `none` and `minimal` are refused. For a routed review with a selected effort, `review_effort` gets a `grok` branch: the command gives that effort exactly once.
- **Home.** `GROK_HOME` and `GROK_LEADER_SOCKET` join the reserved names of `settings._check_delegate_environment`, so the child never gets them and Grok uses `~/.grok` (D8). The wrapper checks that folder with `run_env.checked_config_dir` and refuses `--leader-socket`. Other forwarded names keep the per-name `approved` rule for sensitive names, under the `grok` family key.
- **Claude configuration (D3).** The wrapper sets each `GROK_CLAUDE_*_ENABLED` switch to its verified off value. These names join the reserved names, so a forwarded value cannot override them. Until part I verifies the values, every `grok` run is refused.
- **Fresh process.** A run must execute its tools in the process the wrapper started. If part I finds that a headless run can hand work to an already-running leader, `grok` dispatch stays refused until a transport that forbids it is specified.
- **Review proof.** A review runs `--permission-mode default`, wrapped or not, with the edit and write tools in `--disallowed-tools` and one `--allow` rule for the posting command. Each enabled profile (unwrapped `workspace`, wrapped `disabled`) needs its own proof, because the shared policy grants writes to the worktree. A first-dispatch proof in a throwaway folder must show that an edit tool and a shell command both fail to change the repository, and that the posting command runs. The proof is recorded in the `grok` area (new key) with the executable version and the effective configuration it ran under. `delegate_env.py` refuses a review launch whose profile has no proof matching the current version, coverage and configuration. This is a release condition: until the proof exists, `grok` reviews stay refused.

## D. Units

This spec is one unit under [review-scope.md](review-scope.md) part C: one integration branch cut from the release branch `dev/v0.4.1` and one draft pull request into it, listing the stories below (part I, I2; decision D10). Each story is a sub-branch that passes its `checks` and lints before the next one starts. U1 and U6 change launch permissions, process containment and credential and config policy, which are `security-review-gate` triggers. A unit with a trigger keeps the task-layer tests of C1 rule 2 for every story (review-scope I1, I2, R3). So every story of each unit the owner approved under D10 (U1 to U5 with U7, and U6 on its own) runs its part E modules before it merges into the integration branch, and the unit's modules run again once at its ready point.

Shared scripts are edited in `scripts/`, and every copy under `skills/*/scripts/` is synced; `tests/test_shared_copies.py` checks the copies. The symbols below come from `dev/v0.4.1` at `c833d4da`. Re-read them before implementing, because the line numbers drift.

### U1. Launch and ledger (story: "I can dispatch a task to grok")

- `scripts/delegate_env.py`:
  - `FAMILIES`.
  - The program check: the `executable` and `resolved` paths of the `grok` area in the canonical machine settings, as for Codex. ZCode's check still reads `## ZCode` in `host.md`; `grok` does not copy that.
  - Launch-word detection: `grok` and `grok<suffix>`.
  - The model check: Grok has `-m`, so it is checked, unlike ZCode.
  - `review_effort`: a `grok` branch (C2).
  - The C2 argument checks, in a new function called from `validate_dispatch`, and the permission and profile check, in a new function called after `sandbox_policy.prepare` and before spawn.
  - Leave `launch_install`'s folder forms alone (decision D8).
  - Fixed environment: the compatibility switches from decision D3, reserved in `settings.py`.
- `scripts/sandbox_policy.py` `BYPASS`: add `--always-approve` only. The compound settings are checked by value in C2, not as single tokens. `--yolo` is already listed.
- `scripts/settings.py`: `FAMILIES`, `AGENT_NAMES` (`Grok`), the legacy row patterns (delegate environment, posting), the per-family branches that special-case `zcode`, the reserved names (C2) and the review proof key. `delegate_env.py` reads the delegate environment through `settings.delegate_environment`.
- `scripts/assignments.py` `NAME`: `grok<suffix>` is reserved but has no folder form (decision D8).
- `scripts/review_config.py`: `family_of` and the family lists.
- `skills/delegate/scripts/ledger.py`: `AGENTS`, `COORDINATORS` (decision D11), `INSTALL` and `FAMILIES`. `OUTCOMES` is unchanged.
- Docs:
  - New `skills/delegate/references/agents/grok.md`, with the bullets Headless, Modes, Denials, Result and Provenance and data, the C1 outcome table in its order and the C2 first-dispatch proofs.
  - Its row in `skills/delegate/references/agents.md`.
  - `skills/delegate/SKILL.md` and `references/ledger.md`.
- Tests:
  - `test_delegate_env` covers: the launch form is accepted; a wrong program is refused; a model mismatch is refused; a routed review with a matching effort is accepted and with a mismatching one, `none` or `minimal` refused; each accepted spelling (split, `=`, each listed alias) of a permission, sandbox or effort setting is accepted alone; a missing value, a duplicate under two aliases, a conflicting or disallowed value and each approve or sandbox-off flag are refused; the profile check runs after preparation on the off, uncovered and refused-preparation paths, and a wrapped profile passes only with a prepared wrapper; a review launch without a matching proof is refused; `GROK_HOME`, `GROK_LEADER_SOCKET`, `--leader-socket` and a forwarded `GROK_CLAUDE_*` name are refused; the D3 environment is set, and against a synthetic compatibility fixture no Claude skill, MCP server, hook, rule or agent loads. Fixtures use synthetic names and no credentials, and compare variable names only.
  - `test_ledger` covers the `grok` install grammar.
  - `test_settings_schema` and `test_settings_parity` cover the family word, and `tests/fixtures/settings/baseline/*` is updated.

### U2. Catalog and routing (story: "routing can pick grok by level and kind")

- `scripts/matrix_defaults.json`:
  - Add `families.grok`: `words`, `never`, `encoding` (`flag`), `single_family` (decision D6), `id` regex, `ranks` (none, decision D1), `models` (decision D12), `ladder`, `special`, `strong` and `frontier`.
  - Add `grok` to `contrast_order`.
- `scripts/decision_matrix.py`: the family-to-model-family map (no `unknown` special case), `DISPLAY`, the agent maps, and the allowed-pattern branches that special-case `zcode`.
- Routing scripts:
  - `scripts/run_choice.py` takes `DISPLAY` from `decision_matrix.py`, so it needs no edit of its own.
  - `skills/delegate/scripts/route_pick.py`.
  - `scripts/parallel_slots.py`.
- Setup scripts: `skills/setup/scripts/matrix_setup.py` and `model_table.py`.
- `skills/delegate/references/models.md`: add a `## Grok` block (ids, effort words, no ranks, quota `unverified`).
- Tests:
  - `test_decision_matrix` and its fixtures: `decision_matrix_fixture.py`, `decision_matrix_baseline.py` and the parity baselines under `tests/fixtures/parity-baseline/`.
  - `test_decision_matrix_readers`, `test_decision_source`, `test_decision_outcome`, `test_route_pick`, `test_parallel_slots`, `test_matrix_setup` and `test_token_budget`.

### U3. Setup, scan and status (story: "setup finds grok and records it")

- Scan: `skills/setup/scripts/agent_scan.py` (`AGENTS`, `EXECUTABLES`) and `checkup.py` (inventory rows).
- `scripts/session_start.py`: the families, the quota family and the posting line (`grok: unverified`).
- Setup references: `skills/setup/references/scan.md`, `matrix.md` and `features/delegation.md`.
- `skills/delegate/references/host-template.md`: add a `## Grok` section with the command next to ZCode's. The executable goes in the `grok` area of `settings.json`, not in `host.md`.
- `skills/setup/references/check.md`.
- Tests: `test_agent_scan` (new grok cases), `test_checkup`, `test_session_start` and `test_delegation_mode`.

### U4. Review and merge (story: "grok can review, and grok-written work fails closed")

- `scripts/review_route.py`:
  - `FORMS`: `grok` is `headless`, added only after the C2 review proof (AC5).
  - `AGENT_FAMILY`.
  - `RECORDED_REVIEWER`, the marker reader for round baselines (`marker_family`).
  - `TRAILER` gets no Grok name in v1, so a Grok-written range fails closed (decision D1).
  - No Grok ladder in v1: `model_rank` and `named_rank` read the catalog's `ranks`, which U2 leaves empty.
- `scripts/post_review.py` and `scripts/review_pr.py`: the reviewer family words.
- `skills/review-gate/scripts/merge_check.py`: the `RECORDED_REVIEWER` regex and the known-family set.
- References:
  - `skills/review-gate/references/reviewers.md`, `routing-and-posting.md` and `relay-and-posting-setup.md`.
  - `skills/handoff/SKILL.md`.
- Tests:
  - `test_review_route`: without a `FORMS` entry `grok` is never picked for a review; a range with only a Grok trailer is refused; a `Reviewer: grok` marker tied to an accepted dispatch qualifies as a round baseline.
  - `test_merge_check_fallback`: a `Reviewer: grok` marker counts only with its accepted dispatch and a known evidence family.

### U5. Metrics and afk (story: "metrics and away runs see grok")

- Metrics: `scripts/fnl_metrics.py` (`FAMILIES`; check whether the `SCHEMA` and `docs/specs/usage-metrics.md` change, and update `PRIVACY.md` if they do) and `scripts/project_progress.py` (`AGENTS`, `HOSTS`).
- 0.4.0 removed the dashboard and its process snapshot. `scripts/agent_processes.py` keeps only the load guard's `ps` reader, which has no family list, so it needs no edit.
- `skills/delegate/scripts/afk.py`: `PROGRAMS`, `ADVISOR` and `AGENT_PROGRAMS`.
- `scripts/check-references.py`: the install-word regex and the per-agent docs list.
- Tests: `test_metrics`, `test_project_progress` and `test_upgrade_notes`.

### U6. Shared sandbox coverage (story: "grok runs inside the shared sandbox"; held until D4 and part G are approved)

- `scripts/sandbox_policy.py`:
  - `PROVIDER_HOSTS['grok']`: the xAI endpoints, verified from a real run.
  - `config_folder`: the pinned `~/.grok` (C2), checked with `run_env.checked_config_dir`.
  - Grok's session, log and cache folders under its home: writable.
  - `WRITE_DENIED['grok']`: its login files, settings, hooks, plugins and skills, denied even under a folder the user listed (names from part I).
  - `PROJECT_DENIED`: `.grok`.
  - `KEPT_FILE`, if Grok rewrites a file at every start.
  - `DEFAULT_FOLDER` and `AGENT_FOLDERS`.
- Inside the policy, Grok runs with `--sandbox disabled`. The reason: on macOS a process that is already under Seatbelt cannot apply a narrower Seatbelt profile, which Grok's sandbox guide says too.
- Release condition: U6 does not land, and the wrapped settings of C2 stay refused, until a live run under the policy shows that Grok executes its tools in the wrapped process and reaches no leader (C2, "Fresh process").
- [PRIVACY.md](../../PRIVACY.md) "Shared sandbox" and `CLAUDE.md` (part G1).
- Tests: `test_shared_sandbox` checks that the policy for `grok` holds exactly the listed hosts and folders, that the login and config denials hold under an overlapping listed folder (synthetic fixture files), and that the bypass flags are allowed only when wrapped.

### U7. Product docs (lands with each story that changes them, closed before ready)

Update these to describe the `grok` family:

- `README.md`: the agent tables and the release section.
- `PRIVACY.md`: delegation, a paragraph that says the brief and the repository code Grok reads go to xAI under the user's own account.
- `docs/how-it-compares.md`.
- `skills/help/references/map.md`, plus `skills/delegate.md`, `review-gate.md` and `handoff.md` under `skills/help/references/skills/`.
- `skills/delegate/references/parallel-dispatch.md`.
- `skills/update/references/upgrades.json`: a note that the user may add `grok` through `/setup delegation`.
- `CHANGELOG.md` `Unreleased`.

Diagrams follow the release drift review ([CLAUDE.md](../../CLAUDE.md) "Versions", diagrams paragraph).

## E. Tests per unit

| Unit | Test modules (run by each story before it merges, and at the unit's ready point in one `heavy_run.py run --batch`, part D) |
| --- | --- |
| U1 | `test_delegate_env`, `test_ledger`, `test_settings_schema`, `test_settings_parity`, `test_shared_copies` |
| U2 | `test_decision_matrix`, `test_decision_matrix_readers`, `test_decision_source`, `test_decision_outcome`, `test_route_pick`, `test_parallel_slots`, `test_matrix_setup`, `test_token_budget` |
| U3 | `test_agent_scan`, `test_checkup`, `test_session_start`, `test_delegation_mode` |
| U4 | `test_review_route`, `test_merge_check_fallback` |
| U5 | `test_metrics`, `test_project_progress`, `test_upgrade_notes` |
| U6 | `test_shared_sandbox` |
| all | `python3 scripts/select_tests.py --base origin/dev/v0.4.1` for the final list; `python3 scripts/check-references.py .`; `claude plugin validate .` |

A live proof follows after `grok login`: one dispatched read-only review per enabled profile and one edit task, through `delegate_env.py`, with their ledger lines and their JSON `stopReason`. The review runs are the C2 review proofs; until each passes, review routing stays off for its profile (AC5).

## F. Not changed

- No new hook.
- No new network call by the plugin. Grok contacts xAI with the user's own account, as the other agent programs contact their providers.
- No quota probe in v1.
- No change to the run-name gate, which has no family list.
- No change to how the other four families launch.

## G. `CLAUDE.md` text (draft, **not yet approved**)

### G1. Fourteenth scoped exception, "Host sandboxes" bullet (needed for U6 only)

Add the following to the existing bullet; the rest stays unchanged:

> Inside that policy only, the child runs with its host's own sandbox off (`codex exec --dangerously-bypass-approvals-and-sandbox`, `agy -p` without `--sandbox` and with `--dangerously-skip-permissions` (owner decision, 07/12/2026), `grok` with `--sandbox disabled`, and for a code task `--permission-mode bypassPermissions`, a review keeping `--permission-mode default` (owner decision, pending; design in `docs/specs/grok-family.md`), Claude Code's Bash sandbox off). `delegate_env.py` refuses those flags for any run it has not wrapped, refuses Grok's `--always-approve`, `--yolo` and `--sandbox off` for every run, wrapped or not, and never wraps the Antigravity desktop transport.

"Policy" bullet: add Grok's provider endpoints to "the family's provider endpoints" by naming no host in `CLAUDE.md` (the spec and `sandbox_policy.py` list them). Also extend "one small file per family that … rewrite at every start" with a Grok file only if U6 finds one.

### G2. Quota probe exception, "Commands" bullet (deferred, decision D2)

This lands only if the owner later approves a Grok probe:

> and `grok usage --json`, once for the default install (owner decision, pending; design in `docs/specs/grok-family.md`), which prints the plan's usage limit through Grok's own background service, with `GROK_HOME` left unset so the program resolves its own folder and login.

Before this text can be proposed, the probe needs evidence: the reply shape, whether the background service starts and stays running after the call, and the 30-second limit.

### G3. Independence and higher-model text (no change in v1)

Decision D1 adds no Grok ladder. The ladders in "Higher-model exception" stay as they are, and Grok-written ranges fail closed because no accepted trailer names Grok.

## H. Decisions (owner decision, 15/12/2026: D1 to D12 approved as recommended)

- **D1. Model ranks and the co-author trailer.** Recommend none in v1. A Grok-written range then fails closed at merge, as a ZCode-written one does today. Add the trailer and a ladder in a later spec, once Grok's model ids and trailer form are verified.
- **D2. Quota probe.** Recommend none in v1, so status reports `unverified`. A `grok usage --json` probe can come later under its own `CLAUDE.md` text (G2).
- **D3. Reading Claude Code configuration.** Recommend that `delegate_env.py` set each `GROK_CLAUDE_*_ENABLED` switch to off for every `grok` run, so a delegate does not load the coordinator's skills, MCP servers, hooks, rules or agents. The accepted value spelling is unverified (part I), so every `grok` run is refused until it is verified; forwarded values cannot override the switches (C2).
- **D4. Shared sandbox hosts.** Recommend adding xAI's provider hosts to `PROVIDER_HOSTS` once a real run has verified them (U6, with G1 approved). Until then, `grok` stays uncovered. When the shared sandbox is off, Grok's own `--sandbox workspace` profile applies: it limits writes to the working folder, temporary folders and `~/.grok`, but it does not block child network on macOS.
- **D5. Permission mapping.** Recommend:
  - Code tasks: `--permission-mode acceptEdits`, with `--allow` rules only for the commands the brief names.
  - Reviews: `--permission-mode default`, with the edit tools removed by `--disallowed-tools` and one `--allow` rule for the posting command, wrapped or not (C2, "Review proof").
  - `bypassPermissions` only inside the shared sandbox and only for code tasks. `--always-approve` and `--yolo` never.
  - `plan` is not used for delegate runs.
- **D6. Evidence family.** Recommend leaving `single_family` false. The reason: Grok Build can be configured with other model providers, so a run's family is known only from its reported model. With a reported `grok-*` id in `modelUsage` that `families.grok.models` lists, the evidence family is `grok`; with no report, or an id the catalog does not list, it is `unknown`, and the review earns no credit (AC4). Together with D12's empty seed, this means no `grok` review counts in v1 until the catalog lists Grok's ids.
- **D7. Prompt form.** Recommend `--prompt-file <brief>` over `-p "$(cat <brief>)"`. It avoids the argv length limit and the subcommand-word refusal. The run-name gate and the ledger do not read the prompt, so neither changes.
- **D8. Extra installs.** Recommend one default install in v1: `grok<suffix>` is accepted as a command name, but there is no `--grok-home` folder form and no per-install quota. A `GROK_HOME` folder form (the same checks as `--codex-home`) can follow in its own spec.
- **D9. Updates during a run.** Recommend always passing `--no-auto-update`. The executable check then stays valid for the whole run, and an update never runs inside a dispatch.
- **D10. Pull request shape.** The brief asked for "one PR each under `review-scope.md` part I"; that spec had no part I then. Its part C says one integration branch and one pull request per spec, with stories as sub-branches. Recommend part C: one draft pull request for U1–U5 and U7. U6 lands later, in its own pull request, after G1 is approved. Partly settled since: part I (owner decision, 10/12/2026) covers the release branch and deferred tests, not one pull request per story. It puts the unit's pull request into `dev/v0.4.1` and splits a spec past `PR size limit` by user story (I2, C1 rule 7). Holding U6 back is settled with the rest (15/12/2026).
- **D11. Coordinator.** Recommend that `grok` be a delegate only, not a coordinator, in v1. It stays out of `COORDINATORS` and out of `agents.coordinator` in the settings schema, because the plugin ships no Grok manifest or hooks.
- **D12. Catalog seed.** Recommend seeding `families.grok.models` empty, with the `id` regex `grok-[a-z0-9.-]+`. The user's own matrix cells then name the ids `grok models` prints. Product defaults that pin an id would rest on unverified names. Consequence: a matrix cell is not catalog evidence, so with this seed a `grok` review earns no credit (AC4, D6). Seeding verified ids after part I is the owner's choice.

## I. Unverified points

These need `grok login` on a real install first:

- The model ids from `grok models`, and whether a `grok-*` id appears in the JSON `modelUsage` keys (D6, D12).
- The `grok usage --json` reply shape and the background service it needs (D2).
- The xAI endpoints a run reaches, and any file Grok rewrites at every start (D4, U6).
- The accepted values of the `GROK_CLAUDE_*_ENABLED` switches (D3; a release condition for every `grok` run).
- How a refused tool call shows up in a headless run: answer text, stderr or a JSON field (part C1, `needs-permission`).
- Whether a headless `-p` / `--prompt-file` run attaches to a shared leader process (C2, "Fresh process"; a release condition for U6).
- Every spelling of `--permission-mode` and `--sandbox`, and whether Grok's config can override them (C2).
- The names of Grok's login and config files under `~/.grok` (U6 `WRITE_DENIED`).
- Whether the review form refuses repository writes and allows the posting command, per enabled profile (C2, "Review proof"; a release condition for AC5).
