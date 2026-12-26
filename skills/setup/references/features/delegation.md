# Feature: delegation (user scope)

Needs: the agent scan (`scan.md`), saved under the one approval; declining it ends this feature. Skip when the `delegate` skill is not installed. Approval questions use neutral Yes and No with none preselected, as `interview.md` says; a default or timeout is not consent.

Use [interview.md](../interview.md) (advisory, agent judgment).

Reuse this run's scan; if it is unavailable, leave the inventory unverified and point to `/setup scan`; never guess which families exist. `/setup project` runs no scan: it reads the saved inventory, and without one says "run /setup first".

Show review and planning roles with the other assignment rows. Keep detected helpers and saved routing. Ask only what result the user wants if they have not said. Use [matrix.md](../matrix.md) for the effective grid and its approval. Ask about roles, levels or model IDs only when the user asks to change them. For source states, migration or route refusal, read [Routing sources](../delegation-details.md#routing-sources).

Only on request in the target repository, follow [Project routing override](../delegation-details.md#project-routing-override).

Preview using [converted](../delegation-details.md#converted-host-configuration) or [legacy](../delegation-details.md#legacy-host-configuration) instructions.
The host config row shows the values as text; this preview runs only after the one approval (`core.md`) and must match them; saving sends nothing.
Leave unknown commands as questions in the file rather than guesses.

Grants G6 to G9 follow in the order of `core.md`: [load guard](../load-guard.md), [shared sandbox](../sandbox.md), and on Claude Code [heavy-job gate](../heavy-gate.md).
In `/setup project`, the parallel runs row recommends 3 and family caps none; the user edits them by sentence: an integer from 1 to 32 (runs of the same family share quota pools; the limit counts only this repository), caps as `claude=<n>, codex=<n>, antigravity=<n>`, each n from 1 to the total.
No caps means the total only: existing caps are shown and cleared with `--clear parallel-caps` under the same yes, so an old cap never outlives a smaller total.
These setters have no preview: show the exact value of each entry and write it only after the one approval via `python3 -I <this skill folder>/scripts/project_progress.py settings --set parallel=<n>` and `--set parallel-caps=<list>` (clear with `--clear`); never infer a number from silence. They are saved in the repository's own settings file (`.finolabs/vibecode/settings.json` of the main checkout, approved in the data root); the old user-scope `## Limits` lines and the `## Project settings` section of `host.md` are no longer read.
Validate with `python3 -I <delegate skill folder>/scripts/parallel_slots.py check-config` from the repository and show its understood total, caps and source.
Exit 3 means default or unknown: a never configured repository (no approval record, including a file nobody approved) uses the default of 3 with source `default`; a cap above the total, or an approved settings file later edited, deleted, unsafe or unreadable, prints `unknown`. For broken settings every setter refuses: offer the reset in [project-settings.md](../project-settings.md) after its own yes, then show these rows again. Fix or leave setup unverified; never call a default or unknown the user's choice.
Choosing and honoring caps are advisory (agent judgment); `parallel_slots.py` enforces parsing only, not dispatch admission.
For multiple coordinators, recommend host config and ledger paths writable and readable by each sandbox.

The runtime settings row lists the names recorded for each family and the names the user gives in a sentence; it saves nothing under the one approval, because the writer treats every new name as a consent key. Each new name gets its own writer preview and question among the grants, as G4.

Take names only, never values or source files.
Validate each name against `^[A-Z][A-Z0-9_]{0,63}$`; refuse duplicates and loader/interpreter/proxy controls
(`LD_*`, `DYLD_*`, `BASH_ENV`, `ENV`, `NODE_OPTIONS`, `PYTHON*`, `PERL5*`, `RUBY*`, `GIT_*`, `*_PROXY`, `SSL_CERT_*`,
`NODE_EXTRA_CA_CERTS`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE`, `NODE_TLS_REJECT_UNAUTHORIZED`,
`NODE_PATH`, `PERLLIB`, `SHELLOPTS`, `PS4`, `PROMPT_COMMAND`, `JAVA_TOOL_OPTIONS`).
A name containing KEY, TOKEN, SECRET, PASSWORD, CREDENTIAL, SESSIONID or SESSID anywhere, or
PASS, PASSWD, PASSPHRASE, AUTH, COOKIE, COOKIES, SESSION or PRIVATE as a complete
underscore-delimited part, is sensitive: say so first. For each new name, show the writer preview for that name alone, then ask G4 separately:
"Let <agent family> receive the value of <VARIABLE_NAME> when it starts?"
Yes: Save only this name and its approval in this machine's delegate environment. Later command-line helpers receive its value, which may authorize provider access; the plugin never copies or stores that value.
No: Approve no new name and pass nothing for this request; ask later.
Undo: Remove this name's whole entry for that family, not only its approval; once the read-back no longer lists it, the next handoff omits it.
Choices: "Yes, pass this named setting" / "No, do not pass it".
Offer neutral Yes and No with none preselected; only an explicit Yes
records that name's `; approved: yes`. No, skip or timeout passes nothing. After conversion use `settings_setup.py set delegate_environment` with `--approve delegate_environment.<family>.<NAME>` for that name only, preserving other names and families ([Write converted settings](../machine-settings.md#write-converted-settings)). On a legacy install store names only in canonical
`## Delegate environment`: `- <family>: none` or one `- <family>: <NAME>` per line; sensitive names require
the approval suffix. Never copy a value. `delegate_env.py` strictly checks this section at dispatch.
Explain and report: protection is environment-only; HOME stays and credential files under it, the plugin data
root and keychain-backed helpers remain reachable. Interactive, desktop-app sessions and in-session subagents
are not covered. Support for a private HOME is still undecided. Do not offer or create one in this package.

In `/setup project` (G5), explain that tests run their own code. In `auto`, delegates run the tests and the host reads their receipts (advisory, agent judgment). For Antigravity, list this repo's test and check commands and ask for each: "Let Antigravity run this exact test command again in this repository without asking?"
Yes: Save a remembered permission in Antigravity’s settings and record it in local host.md. Tests run whatever code they contain and may contact services; task data uses Google’s provider.
No: Add no permission or record; ask later.
Undo: Remove the exact permission in Antigravity’s settings and its host.md record.
Choices: "Yes, allow this test command" / "No, add no permission".
Grant only each exact test command, never a wildcard or a general shell; record every granted command in the host config; a grant is for this repository and is not carried to another.
With `agybird`, the first run that needs one reports `needs_permission` and the user picks "allow and remember" (`--grant-scope remember`); without it, the user adds the literal rules to Antigravity's own settings. The host config only records the answer.

Enforcers: asking, previews and the byte-for-byte preservation are agent judgment (advisory); the scan script enforces its own section write.
