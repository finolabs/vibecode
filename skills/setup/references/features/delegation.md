# Feature: delegation (user scope)

Needs: the agent scan (`scan.md`), asked as its own consent; declining it ends this feature. Skip when the `delegate` skill is not installed. Approval questions use neutral Yes and No with none preselected, as `interview.md` says; a default or timeout is not consent.

Every question follows [interview.md](../interview.md) (advisory, agent judgment).

Reuse this run's scan answer if given; otherwise run the scan procedure with the running host passed explicitly, including its model confirmation, preview and clear yes before its section-only write. If it is unavailable, leave the inventory unverified and point to `/setup scan`; never guess which families exist.

Then record what each helper takes with the assignment matrix in [matrix.md](../matrix.md): helpers and roles by multiple choice, then levels, types and model for those, and the judge. Routing reads it only while no confirmed `decision-matrix.json` is in force: the resolver decides its source once per call (`decision_matrix.py summary` prints `source=`). In state `matrix` the file decides levels, roles and order and the assignment matrix is not read; in state `legacy` (or `legacy-newer`, `invalid` or `unsupported` beside a usable section) the assignment matrix is the source of levels and roles (`migrate` converts the unread `## Agent roles` and `## Agent levels`); in state `invalid` or `unsupported` without one there is no route until the file is fixed, rolled back or the plugin updated; the judge is always `host`. When `matrix_setup.py show` prints a `source=` line, say it before anything else and do not ask the assignment matrix questions as if nothing were set. Then offer the decision matrix in [matrix.md](../matrix.md) "Decision matrix": convert an assignment matrix to `decision-matrix.json`, or build one with `matrix_setup.py discover`, `propose`, `preview` and `apply`; `rollback` and `drift` are offered there too.

A repository may reorder or remove, for itself only, the `implement.*` and `plan` candidates the user's confirmed file already has (approved project settings, key `decision-matrix`); it never adds a candidate and never touches another row, and the resolver ignores a refused override, which doctor flags. Offer it only inside the repository and only when the user asks. Show the exact JSON object, ask "Use this routing order for this repository only?" with neutral Yes and No, and only after a clear yes run `python3 -I <this skill folder>/scripts/project_progress.py settings --set 'decision-matrix=<JSON object>'` from inside the repository (clear with `--clear decision-matrix`). It needs a validated repository, records the approved digest and needs no metrics consent; a hand edit of the settings file is never approved (enforcer: `project_progress.py` for the write, the resolver for the rows).

Ask: "Save how this computer starts and shares work with other AI helpers?"
Yes: Save the previewed invocation instructions, reach and limits. Preserve the saved helper list. Saving sends nothing; later helper work uses its provider.
No: Leave the file unchanged; ask later.
Undo: Restore the previous sections or edit them through setup.
Choices: "Yes, save the helper settings" / "No, leave the file unchanged".
After conversion keep invocation instructions and the briefs folder in prose. Save reach with `settings_setup.py set reach` and heavy-job limits, the light-slot limits and the unit-test memory limits with `settings_setup.py set heavy_jobs.limits` (`load`, `memory_gb`, `unit_test_memory_gb`, `unit_test_ceiling_gb`, `memory_window_seconds`, `swapout_mb_per_second`, `wait_minutes`, `max_minutes`, `light_slots`, `light_load`), and the review brief's limits with `settings_setup.py set reviews` (`review_test_modules`, `pr_size_limit`, keeping the other review keys). Follow the preview and confirmation in [core.md](../core.md) for each change. Preserve the scanned inventory. On a legacy install create the prose from `delegate`'s `references/host-template.md`, preserving the scan section byte for byte, and fill how this computer invokes the present agents and the durable folder for briefs and logs. The template holds prose only, so write the two machine sections below by hand in canonical `host.md`, in exactly these shapes:

- `## Coordinators and reach`: one table whose header row is `| Coordinator | Claude Code | Codex | Antigravity | ZCode |`, then the separator row, then one row per agent that may coordinate, named as in the header, with `—` in its own column and `yes` or `no: <reason>` in each other column. A row of another width, or a header that does not start with `Coordinator`, is ignored, so every `no` in it is lost.
- `## Heavy jobs`: `- Load limit: <n>`, `- Memory minimum GB: <n>`, `- Unit test memory minimum GB: <n>`, `- Unit test memory ceiling GB: <n>`, `- Memory window seconds: <n>`, `- Swap-out limit MB per second: <n>`, `- Wait cap minutes: <n>`, `- Max job minutes: <n>`, `- Light slots: <n>` and `- Light load: <n>`. A missing line takes its default (25, 4, 0.5, 2, 60, 5, 40, 90, 3 and 15); these are starting values, not measured safe limits.

Leave unknown commands as questions in the file rather than guesses.

Offer [load guard](../load-guard.md), then [shared sandbox](../sandbox.md). On Claude Code, [heavy-job gate](../heavy-gate.md).
Ask as free text, inside the repository being set up: "How many agent runs may work at the same time in this repository?"
Recommend a small number such as 3 to start; accept an integer from 1 to 32; without an answer the repository keeps the default of 3. Explain that runs of the same family share quota pools, that the limit counts only this repository and that other repositories keep their own.
Then ask as optional free text: "Any per-family caps for claude, codex or antigravity in this repository? Leave blank for the total limit only."
Accept any subset as `claude=<n>, codex=<n>, antigravity=<n>`, each n from 1 to the total. A blank answer means the total only: if caps already exist, show them and clear them with `--clear parallel-caps` after the same yes, so an old cap never outlives a smaller total.
Preview the entries and write each only after a yes, through `python3 -I <this skill folder>/scripts/project_progress.py settings --set parallel=<n>` and `--set parallel-caps=<list>` (clear with `--clear`); never infer a number from silence. They are saved in the repository's own settings file (`.finolabs/vibecode/settings.json` of the main checkout, approved in the data root); the old user-scope `## Limits` lines and the `## Project settings` section of `host.md` are no longer read.
Validate with `python3 -I <delegate skill folder>/scripts/parallel_slots.py check-config` from the repository and show its understood total, caps and source.
Exit 3 means default or unknown: a never configured repository (no approval record, including a file nobody approved) uses the default of 3 with source `default`; a cap above the total, or an approved settings file later edited, deleted, unsafe or unreadable, prints `unknown`. For broken settings every setter refuses: offer the reset in [project-settings.md](../project-settings.md) after its own yes, then ask these questions again. Fix or leave setup unverified; never call a default or unknown the user's choice.
Asking and honoring caps are advisory (agent judgment); `parallel_slots.py` enforces parsing only, not dispatch admission.
When more than one agent coordinates, recommend a host config and ledger path every coordinator's sandbox can read and write.

For each present agent family, ask: "Let <agent family> receive any named runtime settings when it starts?"
Yes: Ask for setting names only, then save confirmed names in this machine's delegate environment; sensitive names need separate approval. Later command-line helpers receive those values and may use their provider; saving names sends nothing.
No: Keep the default none for this setup; an existing section stays unchanged unless separately approved. Ask later.
Undo: Remove approved names or set that family to none in the section.
Choices: "Yes, choose setting names" / "No, pass no new settings".

Default none. After Yes ask for names only, never values or source files.
Validate each name against `^[A-Z][A-Z0-9_]{0,63}$`; refuse duplicates and loader/interpreter/proxy controls
(`LD_*`, `DYLD_*`, `BASH_ENV`, `ENV`, `NODE_OPTIONS`, `PYTHON*`, `PERL5*`, `RUBY*`, `GIT_*`, `*_PROXY`, `SSL_CERT_*`,
`NODE_EXTRA_CA_CERTS`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE`, `NODE_TLS_REJECT_UNAUTHORIZED`,
`NODE_PATH`, `PERLLIB`, `SHELLOPTS`, `PS4`, `PROMPT_COMMAND`, `JAVA_TOOL_OPTIONS`).
For each name containing KEY, TOKEN, SECRET, PASSWORD, CREDENTIAL, SESSIONID or SESSID anywhere, or
PASS, PASSWD, PASSPHRASE, AUTH, COOKIE, COOKIES, SESSION or PRIVATE as a complete
underscore-delimited part, ask separately:
"Let <agent family> receive the value of <VARIABLE_NAME> when it starts?"
Yes: Save only this name and its approval in this machine's delegate environment. Later command-line helpers receive its value, which may authorize provider access; the plugin never copies or stores that value.
No: Approve no new name and pass nothing for this request; ask later.
Undo: Remove this name’s approval from that section before the next handoff.
Choices: "Yes, pass this named setting" / "No, do not pass it".
Offer neutral Yes and No with none preselected; only an explicit Yes
records that name's `; approved: yes`. No, skip or timeout passes nothing. After conversion use `settings_setup.py set delegate_environment` and its approvals, preserving other names and families as [core.md](../core.md) describes. On a legacy install store names only in canonical
`## Delegate environment`: `- <family>: none` or one `- <family>: <NAME>` per line; sensitive names require
the approval suffix. Never copy a value. `delegate_env.py` strictly checks this section at dispatch.
Explain and report: protection is environment-only; HOME stays and credential files under it, the plugin data
root and keychain-backed helpers remain reachable. Interactive, desktop-app sessions and in-session subagents
are not covered. Private HOME remains an open owner decision; do not offer or create one in this package.

When Antigravity is a delegate, list this repository's test and check commands and ask for each: "Let Antigravity run this exact test command again in this repository without asking?"
Yes: Save a remembered permission in Antigravity’s settings and record it in local host.md. Tests run whatever code they contain and may contact services; task data uses Google’s provider.
No: Add no permission or record; ask later.
Undo: Remove the exact permission in Antigravity’s settings and its host.md record.
Choices: "Yes, allow this test command" / "No, add no permission".
Say that a granted test command runs whatever code the tests contain. Grant only each exact test command, never a wildcard or a general shell; record every granted command in the host config; a grant is for this repository and is not carried to another.
With `agybird`, the first run that needs one reports `needs_permission` and the user picks "allow and remember" (`--grant-scope remember`); without it, the user adds the literal rules to Antigravity's own settings. The host config only records the answer.

Enforcers: asking, previews and the byte-for-byte preservation are agent judgment (advisory); the scan script enforces its own section write.
