# Delegation host config: <machine name>

Machine-specific facts for the `delegate` skills. The skills hold what is true on any host; this file holds paths, commands and permission rules for one machine. Keep it as `host.md` under the resolved data root so plugin updates never overwrite it. `ORCHESTRATION_HOST_CONFIG` may supply non-consent settings only; opt-ins and Routing always use the canonical file. When more than one agent coordinates, use `setup` to locate the data root where every coordinator's sandbox can read and write it and its `ledger.jsonl`. Changing an allow-rule or a shared setting listed here needs the owner's approval.

## Delegation mode

suggest

## Routing

on

## Agents on this machine

Coordinator: unverified

| Agent | Present | Version | Allowed models (confirmed by user) | Checked |
| --- | --- | --- | --- | --- |
| Claude Code | unverified | unverified | unverified | unverified |
| Codex | unverified | unverified | unverified | unverified |
| Antigravity | unverified | unverified | unverified | unverified |
| ZCode | unverified | unverified | unverified | unverified |

## Delegate environment

<!--
The `Delegate environment` section accepts only blank lines and `- <family>: none` or one
`- <family>: <NAME>` per variable; replace `none` when adding names. Families are `claude`, `codex`,
`antigravity`, `zcode`. Names match `^[A-Z][A-Z0-9_]{0,63}$`, with no duplicates, values or wildcards.
Loader/interpreter controls, `GIT_*`, `*_PROXY`, `SSL_CERT_*` are refused by `delegate_env.py`.
A name containing KEY, TOKEN, SECRET, PASSWORD, CREDENTIAL, SESSIONID or SESSID anywhere, or
PASS, PASSWD, PASSPHRASE, AUTH, COOKIE, COOKIES, SESSION or PRIVATE as a complete
underscore-delimited part, needs its own setup Yes and No naming both name and family;
only that Yes records `- <family>: <NAME>; approved: yes`.
The wrapper reads canonical host config, not an environment-selected file. Default: none.
HOME remains: protection is environment-only; credential files remain reachable. Report this residual risk.
Private HOME is an open owner decision and is not offered or created in this package.
-->

- claude: none
- codex: none
- antigravity: none
- zcode: none

## Review posting

- claude: unverified (checked 2026-11-07)
- codex: unverified (checked 2026-11-07)
- antigravity: unverified (checked 2026-11-07)
- zcode: unverified (checked 2026-11-07)

## Reviews

- Rework limit: 4
- Fix-now cap: 5
- Review test modules: 4
- PR size limit: 1500

`Review test modules` caps the test modules one review runs, through `heavy_run.py` and at most two per command; absent means 4. `PR size limit` is the changed-line count above which a unit's pull request is split by pillar, not by task (`commit-messages` "Branches"); absent means 1500. Both are advisory (agent judgment).

How many rework rounds `review-gate` runs before it hands the remaining findings to the owner: 2, 3 or 4; absent or invalid means 2. `/setup delegation` asks it with the roles. `ledger.py finish` refuses more rounds than this without a `--reason` (script-enforced); stopping at it is advisory (agent judgment).

- Same-family security fallback: no (<YYYY-MM-DD>)

Written only by `/setup roles` after its own question and preview. `yes (<YYYY-MM-DD>)` lets `merge_check.py --independent --fallback-family <family>` count same-family reviews outside an away lease when every other present family is positively out of quota, with the exact fallback reviewer line on each marker (`review-gate` "Who reviews"); `no`, a missing or malformed line, or a future date counts as no.

- Auto-merge: off (<YYYY-MM-DD>)

Written only by `/setup auto-merge` after its own question and preview. `on (<YYYY-MM-DD>)` lets the coordinator or the authoring session merge a pull request without asking when `merge_check.py --auto-merge` prints `AUTO-MERGE OK`; a repository's approved `auto-merge` project setting overrides it there. `off`, a missing or malformed line, or a future date counts as off.

## Quota probe

- Quota probe: off
- Date: <YYYY-MM-DD>

Advisory (agent judgment): use `/setup quota` to opt in after the scan and confirm its path preview. The setup script writes `Agents`, `Executable <agent>`, optional `Interpreter <agent>`, `Claude config: <label>: <absolute folder>` lines, `Codex home: <label>: <absolute folder>` lines (none for the default `~/.codex` alone; with any, `default` names exactly `~/.codex`, at most four per family) and an optional `Weekly floor: <family>/<label>=<percent>, ...` line (10 to 95: weekly quota left below which that install counts as a reserve unless it is already out); replace this explanation with that generated section when enabling. The on-demand `quota_probe.py read --family <f>` command enforces the canonical opt-in, a minimum 15-minute age, backoff, one in-flight reading and `FNL_QUOTA_PROBE=off`; hooks start no reading. Before routing, run `read` for each candidate family, then `status`. Claude Code alone can record a family-and-time StopFailure rate-limit marker; a newer successful reading overrides it and its advisory exclusion expires at the eligible reset or after one hour, never over five hours. They store only usage pools and measured times in `state/quota/quota.json`, with no environment redirect. Routing is advisory: a fresh reading below 10% on a pool the run spends makes the install out. An install below its weekly floor on a weekly pool it spends is a reserve if it is not out. An expired or otherwise unverified reading excludes nothing, and the user's statement wins. Claude uses `session` (5h) and `week-all` separately for each install.

## Machine rules

The parallel run limit, ledger name, task file and display label live in each repository's own settings file (set with `setup delegation`); a `## Limits` section sets nothing (`parallel_slots.py check-config` reports it).

- Machine role: <daily workstation | CI box>. Heavy jobs at one time: <1>.
- Heavy jobs: <container-backed suites, scale measurements, end-to-end suites>.
- Fixture size for local tests and measurements: <e.g. about 1,000 items unless the owner asks for more>.

## Heavy jobs

- Load limit: 25
- Memory minimum GB: 4
- Unit test memory minimum GB: 0.5
- Unit test memory ceiling GB: 2
- Memory window seconds: 60
- Swap-out limit MB per second: 5
- Wait cap minutes: 40
- Max job minutes: 90

On macOS a start also waits until memory pressure has read normal for the whole window and swap-outs over it average at most the limit; an unreadable reading waits. Starting values, not measured safe limits: tune them here.

The lock itself needs no setting: `heavy_run.py` keeps it in the fixed anchor folder, so relocating the data root does not move it.


## Effort preference

Optional. The plugin chooses the model and effort per dispatch from the work, with `medium` effort by default for every agent, reviews included; `high` only for very hard and ultra hard work (very complex work, complex UI), and `xhigh` or `max` only after a `high` run fell short (`grade.md`, `models.md` "Tiers"). Write a different default here, for example "<effort level> for <which agents or kinds of work>", and it overrides that default for this machine.

## Briefs folder

Durable, never `/tmp` or a session scratchpad. Default: `.finolabs/` at the main checkout's root, as `delegate` "Where files go" says. Per-project exceptions: <project → folder>.

Brief preamble that lets a delegated agent skip its own workflow entry read: "<preamble text>".

## Coordinators and reach

Which agent can coordinate on this machine, and which delegates each one can reach (`agents.md` "When an agent coordinates"). A delegate marked unreachable is skipped by routing. `/setup scan` prefills suggested reach with present agents other than the recorded coordinator; the user still confirms reachability and permission. Presence in `Agents on this machine` restricts this table: a reach entry never makes an absent family eligible.

| Coordinator | Claude Code | Codex | Antigravity | ZCode |
| --- | --- | --- | --- | --- |
| Claude Code | — | <yes / no: reason> | <yes / no: reason> | <yes / no: reason> |
| Codex | <yes / no> | — | <yes / no> | <yes / no> |
| Antigravity | <yes / no> | <yes / no> | — | <yes / no> |
| ZCode | <yes / no> | <yes / no> | <yes / no> | — |

## Instruction check

- Instruction check: <on | off>. Default off. `on` means the user approved, on <DD/MM/YYYY>, sending lines of their private instruction files to the small host model for the Check judgment items; retention is the host provider's. It is separate from the routing approval and is global to this machine; turning it off takes effect on the next run.

This section replaces `## Route judgment` (0.3.2), which nothing reads: `matrix_setup.py migrate` moves its `Instruction check` line here and removes it.

Judge selection lives only in canonical `## Assignment matrix`; without a valid, consented matrix the judge is `host`. `judge.py` makes no call; its `validate` takes at most 24 cases per run.

`/setup delegation` writes `## Assignment matrix` (`matrix_setup.py`; `migrate` builds it from the old sections, asks for a new consent and removes them in the same write). It replaces `## Agent roles` and `## Agent levels`, which only `migrate` reads: without a matrix no review role and no levels are set and the judge is `host`. A valid matrix with its own yes consent alone decides roles and judge, and a role no line names is unassigned; an invalid matrix or one without consent leaves roles and judge unset, never falling back to the old sections. Its shape, shown indented here so that no reader takes it for a section:

    ## Assignment matrix

    - Consent: yes (<YYYY-MM-DD>)
    - Judge: <host>
    - <agent>: levels <L>-<H>[; works on <type>, ...][; model <id>][; roles <role>, ... | roles none]

Agents are `claude`, `codex`, `antigravity`, `zcode` or an extra Claude Code or Codex command (`claude<suffix>`, `codex<suffix>`); types are `frontend`, `design`, `video`, `three-d`, `image-generation`, `transcription`; roles are `code-review`, `security-review`, `navigator`, `advisor`, `ui-review`, each named by one agent at most.

## Dispatch marker

Each headless command below passes the id printed by `ledger.py start` with the wrapper’s `--dispatch-id` option. Use the recorded absolute executable path. A saved shell-function or third-party launcher that lacks an executable record can still use its inherited dispatch id in 0.4.0. `delegate_env.py` requires an unused start for the routed agent and install, and checks the model when the command takes one. Usage metrics also use the id to identify delegated sessions. It is a short label and carries no task data.

## Claude Code

- First lint the brief with `brief_check.py` from `handoff`; set `umask 077` and create the private log folder as the common procedure in `agents.md` requires; the wrapper checks its mode. Headless command: python3 -I <delegate skill folder>/scripts/delegate_env.py --family claude --dispatch-id <id> --hard-cap-minutes <minutes> -- <claude path> -p "$(cat "$B")" --model <full model id> --effort <effort> --output-format json --max-turns <n> --max-budget-usd <cap> --allowedTools "<tools the brief needs>" < /dev/null; add `--no-session-persistence` for a one-shot run (review, advice, a small task with no rework round expected).
- Allowed models: <full model ids>.
- With `## Sandbox` on: the same command with its shared sandbox form (`agents/claude-code.md`).
- How task sessions start on this host: <desktop app session tools | `claude -p` headless>.
- Session title convention: <`<emoji> <project> <scope>: <activity>` as `tidy` says, or this machine's own>.

## Codex

Invocation with a hard cap and the extra directories the toolchain needs:

```bash
B="<brief file>"; O="<logs folder>"; W="<worktree>"; T="<ledger id>-<slug>"  # slug: a-z, 0-9, -, at most 40 characters
umask 077
# Prepare the private log folder first, as the common procedure in agents.md requires.
python3 -I <handoff skill folder>/scripts/brief_check.py "$B" || exit 1
python3 -I <delegate skill folder>/scripts/delegate_env.py --family codex --dispatch-id <id> --hard-cap-minutes <minutes> -- <codex path> exec \
  -m <model> -c model_reasoning_effort=<effort> -s workspace-write -C "$W" -o "$O/$T-last.txt" "$(cat "$B")" \
  < /dev/null > "$O/$T-codex.log" 2>&1; echo "$T=$?"
```

- Allowed models: <list>.
- One-shot runs (reviews, advice, small tasks with no rework round expected): add `--ephemeral` after `exec`, so no session file is saved.
- Reviews and advice: `-s read-only`, or `python3 -I <delegate skill folder>/scripts/delegate_env.py --family codex --dispatch-id <id> --hard-cap-minutes <minutes> -- <codex path> exec review --ephemeral -m <model> -c model_reasoning_effort=<effort> --base <branch>`.
- With `## Sandbox` on: the same command with its shared sandbox form (`agents/codex.md`) in place of `-s`, `--add-dir` and the network overrides.
- Machine quirks: <e.g. broken Node shim on PATH, missing `timeout`>.

## Antigravity

- Transport: <desktop (agybird `--via desktop`, macOS, the signed-in app with Accessibility granted to the coordinator's app) / cli>. Desktop comes first; `agy -p` is used only when desktop cannot be, or when the work must run a chosen model (`agents/antigravity.md` "Transport: the desktop app first"). agybird version: <version, which sets the machine-wide desktop slot>. App permissions preset: <Request Review / Default / Auto / Turbo>, the user's own, as a record only. Projects open in the app: <the long-lived worktree per repository>.
- Desktop command: FNL_DISPATCH_ID=<id> python3 -I <delegate skill folder>/scripts/delegate_env.py --hard-cap-minutes <minutes> --family antigravity -- <recorded node> <recorded desktop.mjs> ... --via desktop, with no `--model` (the app's model; the ledger records `--model app`).
- First lint with `brief_check.py` from `handoff`; set `umask 077` and create the private log folder as the common procedure in `agents.md` requires; the wrapper checks its mode. Fallback command: python3 -I <delegate skill folder>/scripts/delegate_env.py --family antigravity --dispatch-id <id> --hard-cap-minutes <minutes> -- <agy path> -p "$(cat "$B")" --model <model id with its effort suffix> --mode accept-edits --output-format json --print-timeout 30m.
- With `## Sandbox` on: the fallback command with its shared sandbox form (`agents/antigravity.md`).
- Allowed models and their pools: <list>.
- For runs outside the shared sandbox, per-run settings file with allow-rules: <path>. Global allow-rules: <file path and the command prefixes allowed>. Everything else is soft-denied.
- Rules the user granted per repository (test and check commands), as a record only: the grant itself lives in Antigravity's settings or the user's answer. <repository: literal commands, date approved>.

## ZCode

- Executable: <confirmed absolute path to the zcode executable>
- ZCode version and the date of the permission check in `agents/zcode.md` "ZCode": <version, date, result>.
- Command: python3 -I <delegate skill folder>/scripts/delegate_env.py --family zcode --dispatch-id <id> --hard-cap-minutes <minutes> -- <executable> --prompt "$(cat "$B")" --cwd <worktree, absolute> --mode edit --disallowed-tools "AskUserQuestion EnterPlanMode ExitPlanMode" --output-format json --no-color. Use `--mode plan` for advice. Never `yolo`, `guarded` or `build`.
- Model the user configured in ZCode for delegation, as a record only (ZCode takes no model flag): <model id>.
- ZCode's configuration folder on this machine, if the user wants it recorded: <path>.

