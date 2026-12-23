# Delegation host config: <machine name>

Machine-specific prose for the `delegate` skills. The skills hold what is true on any host; this file holds paths, commands and permission rules for one machine. Keep it as `host.md` under the resolved data root so plugin updates never overwrite it. Changing an allow-rule or a shared setting listed here needs the owner's approval.

This file keeps prose only, which the host agent reads. Every setting that a script reads (delegation mode, routing, agents on this machine, reach, delegate environment, review posting, review limits, same-family security fallback, auto-merge, quota probe, heavy-job limits, gate and load guard, shared sandbox, afk choices, project progress, compaction stop, instruction check) lives in `settings.json` beside this file, written only through `/setup`, which also keeps the assignment in `decision-matrix.json`. A new install starts with this prose and no machine sections: `/setup` offers to create `settings.json` and writes each area there. An install that has not converted keeps those sections in its own `host.md` and is read as before until `/setup` converts it. `/setup doctor` reports where each area is read from. When more than one agent coordinates, use `setup` to locate the data root where every coordinator's sandbox can read and write it and its `ledger.jsonl`. `ORCHESTRATION_HOST_CONFIG` may supply non-consent settings only; opt-ins and Routing always use the canonical files.

Every limit a script reads has a `settings.json` key: under `reviews`, `review_test_modules` (the test modules one review runs, through `heavy_run.py` and at most two per command; default 4, 0 to 20) and `pr_size_limit` (the changed-line count above which a unit's pull request is split by pillar, not by task, `commit-messages` "Branches"; default 1500, at least 100), both advisory (agent judgment); under `heavy_jobs.limits`, `light_slots` (default 3, 1 to 6), `light_load` (default 15, any positive number), `unit_test_memory_gb` and `unit_test_ceiling_gb` (defaults 1.5 and 2, 0.125 to 4). An unconverted `host.md` names them `Review test modules`, `PR size limit`, `Light slots`, `Light load`, `Unit test memory minimum GB` and `Unit test memory ceiling GB`, and conversion carries them. The `## ZCode` `- Executable:` row is the one value left here: `delegate_env.py` reads it from this file on every install.

## Machine rules

The parallel run limit, ledger name, task file and display label live in each repository's own settings file (set with `/setup project`); a `## Limits` section sets nothing (`parallel_slots.py check-config` reports it).

- Machine role: <daily workstation | CI box>. Heavy jobs at one time: <1>.
- Heavy jobs: <container-backed suites, scale measurements, end-to-end suites>.
- Fixture size for local tests and measurements: <e.g. about 1,000 items unless the owner asks for more>.

## Effort preference

Optional. The model and the effort of each dispatch are what `decision_matrix.py resolve` prints for its row and level (`grade.md`); to change them on this machine, confirm other cells through `/setup delegation`. A note written here, for example "<effort> for <which agents or kinds of work>", is the user's preference that setup reads when it proposes cells; it changes no route by itself (advisory, agent judgment).

## Briefs folder

Durable, never `/tmp` or a session scratchpad. Default: `.finolabs/` at the main checkout's root, as `delegate` "Where files go" says. Per-project exceptions: <project → folder>.

Brief preamble that lets a delegated agent skip its own workflow entry read: "<preamble text>".

## Plugin builds

- Development build, run from a checkout: <install → checkout path>.
- Published release: <install → catalog or release tag>.

After each release, pin the new tag in the catalog the released installs use, then update each of them (`/update`) and check the version in the host's own plugin list.

## Dispatch marker

Each headless command below passes the id printed by `ledger.py start` with the wrapper’s `--dispatch-id` option. Use the recorded absolute executable path. A saved shell-function or third-party launcher that lacks an executable record can still use its inherited dispatch id in 0.4.0. `delegate_env.py` requires an unused start for the routed agent and install, and checks the model when the command takes one. Usage metrics also use the id to identify delegated sessions. It is a short label and carries no task data.

Run `ledger.py start --details` and copy its `label:` line as the run's name and Bash description, and its `log:` line as `<log stem>`. Every headless command writes its stdout to `"<log stem>.json"` or `"<log stem>.log"` literally, never through a shell variable, so the run-name gate can compare it (`docs/specs/run-names.md`).

- Run log names: migrated (<the date setup wrote this file>)

### Deny knowledge tools at launch

Optional recipe (advisory, agent judgment). Confirm the knowledge server name on the routed install using its supported tool inventory. Use that name in place of `demo-notes`. Add the flag to the host command after the wrapper delimiter. Keep the brief's write constraint for file-backed stores and hosts without a per-run deny flag.

- Claude Code: add `--disallowedTools 'mcp__demo-notes__*'` before `-p` in the headless command. [CLI reference](https://code.claude.com/docs/en/cli-reference)
- Codex: add `-c 'mcp_servers.demo-notes.enabled=false'` after `exec` and before the brief. For a bundled server, use the install's plugin and server IDs, for example `-c 'plugins."demo-helper@demo-market".mcp_servers.demo-notes.enabled=false'`. [Configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference)

## Claude Code

- First lint the brief with `brief_check.py` from `handoff`; set `umask 077` and create the private log folder as the common procedure in `agents.md` requires; the wrapper checks its mode. Headless command: python3 -I <delegate skill folder>/scripts/delegate_env.py --family claude --dispatch-id <id> --hard-cap-minutes <minutes> -- claude -p "$(cat "$B")" --model <full model id> --effort <effort> --output-format json --max-turns <n> --max-budget-usd <cap> --allowedTools "<tools the brief needs>" < /dev/null > "<log stem>.json" 2> "<log stem>.err"; add `--no-session-persistence` for a one-shot run (review, advice, a small task with no rework round expected).
- Allowed models: <full model ids>.
- Installs: <label → config folder, how it starts, quota label>. An install behind a gateway starts through the launcher that sets its gateway (for example the user's shell function); a command that only sets `CLAUDE_CONFIG_DIR` reaches no gateway and reports "Not logged in". Installs of one family are used in the decision matrix's order, and `route_pick.py` drops a later install while an earlier one is eligible.
- With the shared sandbox on: the same command with its shared sandbox form (`agents/claude-code.md`).
- How task sessions start on this host: <desktop app session tools | `claude -p` headless>.
- Session title convention: <`<emoji> <project> <scope>: <activity>` as `tidy` says, or this machine's own>.

## Codex

Invocation with a hard cap and the extra directories the toolchain needs:

```bash
B="<brief file>"; W="<worktree>"
umask 077
# Prepare the private log folder first, as the common procedure in agents.md requires.
python3 -I <handoff skill folder>/scripts/brief_check.py "$B" || exit 1
python3 -I <delegate skill folder>/scripts/delegate_env.py --family codex --dispatch-id <id> --hard-cap-minutes <minutes> -- codex exec \
  -m <model> -c model_reasoning_effort=<effort> -s workspace-write -C "$W" -o "<log stem>-last.txt" "$(cat "$B")" \
  < /dev/null > "<log stem>.log" 2>&1; echo "<id>=$?"
```

- Allowed models: <list>.
- Installs: <label → home folder (CODEX_HOME), executable or wrapper, workspace, quota label>.
- One-shot runs (reviews, advice, small tasks with no rework round expected): add `--ephemeral` after `exec`, so no session file is saved.
- Reviews and advice: `-s read-only`, or `python3 -I <delegate skill folder>/scripts/delegate_env.py --family codex --dispatch-id <id> --hard-cap-minutes <minutes> -- codex exec review --ephemeral -m <model> -c model_reasoning_effort=<effort> --base <branch> < /dev/null > "<log stem>.log" 2>&1`.
- With the shared sandbox on: the same command with its shared sandbox form (`agents/codex.md`) in place of `-s`, `--add-dir` and the network overrides.
- Machine quirks: <e.g. broken Node shim on PATH, missing `timeout`>.

## Antigravity

- Transport: <desktop (agybird `--via desktop`, macOS, the signed-in app with Accessibility granted to the coordinator's app) / cli>. Desktop comes first; `agy -p` is used only when desktop cannot be, or when the work must run a chosen model (`agents/antigravity.md` "Transport: the desktop app first"). agybird version: <version, which sets the machine-wide desktop slot>. App permissions preset: <Request Review / Default / Auto / Turbo>, the user's own, as a record only. Projects open in the app: <the long-lived worktree per repository>.
- Desktop command: FNL_DISPATCH_ID=<id> python3 -I <delegate skill folder>/scripts/delegate_env.py --hard-cap-minutes <minutes> --family antigravity -- <recorded node> <recorded desktop.mjs> ... --via desktop > "<log stem>.log" 2>&1, with no `--model` (the app's model; the ledger records `--model app`).
- First lint with `brief_check.py` from `handoff`; set `umask 077` and create the private log folder as the common procedure in `agents.md` requires; the wrapper checks its mode. Fallback command: python3 -I <delegate skill folder>/scripts/delegate_env.py --family antigravity --dispatch-id <id> --hard-cap-minutes <minutes> -- agy -p "$(cat "$B")" --model <model id with its effort suffix> --mode accept-edits --output-format json --print-timeout 30m > "<log stem>.json" 2> "<log stem>.err".
- With the shared sandbox on: the fallback command with its shared sandbox form (`agents/antigravity.md`).
- Allowed models and their pools: <list>. Routing refuses a model `agy models` no longer offers (0.4.2 and later); record a new model with `/setup scan`, then change the matrix with `/setup delegation`.
- For runs outside the shared sandbox, per-run settings file with allow-rules: <path>. Global allow-rules: <file path and the command prefixes allowed>. Everything else is soft-denied.
- Rules the user granted per repository (test and check commands), as a record only: the grant itself lives in Antigravity's settings or the user's answer. <repository: literal commands, date approved>.

## ZCode

- Executable: <confirmed absolute path to the zcode executable>
- ZCode version and the date of the permission check in `agents/zcode.md` "ZCode": <version, date, result>.
- Command: python3 -I <delegate skill folder>/scripts/delegate_env.py --family zcode --dispatch-id <id> --hard-cap-minutes <minutes> -- <executable> --prompt "$(cat "$B")" --cwd <worktree, absolute> --mode edit --disallowed-tools "AskUserQuestion EnterPlanMode ExitPlanMode" --output-format json --no-color > "<log stem>.json" 2> "<log stem>.err". Use `--mode plan` for advice. Never `yolo`, `guarded` or `build`.
- Model the user configured in ZCode for delegation, as a record only (ZCode takes no model flag): <model id>.
- ZCode's configuration folder on this machine, if the user wants it recorded: <path>.
