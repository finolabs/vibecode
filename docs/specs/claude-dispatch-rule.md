# Claude Code dispatch permissions

Status: accepted; owner decision for 0.4.0; live Claude Code matching pending after merge.

Owner decision, 08/12/2026, for 0.4.0. Claude Code's auto-mode classifier can deny a headless dispatch when it sees a sandbox bypass flag. The coordinator supplies that flag visibly. The wrapper starts the child inside `srt` or refuses the bypass. Setup offers a separate permission decision for users who want these runs to proceed without a prompt.

## Rule forms

Setup substitutes this installation's absolute resolved delegate skill wrapper for W, and the command names `codex` and `agy` for C and A. Paths must consist entirely of literal rule characters. Each chosen family gets its direct and capped forms.

```text
Bash(python3 -I W --family codex --dispatch-id * -- C exec *)
Bash(python3 -I W --family codex --dispatch-id * --hard-cap-minutes * -- C exec *)
Bash(python3 -I W --family antigravity --dispatch-id * -- A -p *)
Bash(python3 -I W --family antigravity --dispatch-id * --hard-cap-minutes * -- A -p *)
```

Each rule fixes the interpreter, wrapper and family before the first wildcard. The child delimiter, command name and subcommand are adjacent literals. A wildcard can span several words. The argument-id form requires the family first, one value per wrapper option and a single delimiter. The wrapper refuses reserved wrapper options in child arguments and finds the literal family's command on PATH and checks it before launch. The remaining child arguments are variable.

The wrapper checks the id against its unused ledger start and supplies it to the child's existing `FNL_DISPATCH_ID` readers. A different inherited id is refused. Existing commands with an inherited id remain supported, including the separately recorded desktop interpreter and script and shell-function launchers. A ZCode executable recorded under `## ZCode` can use the argument form through its normal permission flow. For a cap of 1–1440 minutes, the wrapper starts a process group, sends TERM at its monotonic deadline and KILL after a ten-second grace, and records `ended` with exit `hard_cap`. The wrapper returns 124 for a timeout. On macOS it requests idle-sleep prevention for the capped child with a fixed `/usr/bin/caffeinate -i -w <pid>` invocation. Failure to start the helper leaves the cap in force.

## Consent and undo

Adding requires the canonical shared sandbox to be on. Target the default Claude Code settings or one listed install. The add preview shows only new rules for the selected families and rechecks their executable records on apply. Removal previews a count across both families in the chosen install. It recognizes the original id-first grammar and the family-first grammar, including rules for former wrapper and executable paths, even after the sandbox is turned off. Both operations require an explicit yes and the full preview digest within one hour. Apply rechecks the target, settings hash and mode, backs up existing settings, and preserves unrelated values. The replacement is first written to a temporary file and synced to disk. Directly before the rename, apply reads the target again and refuses with "target changed; preview again" when bytes or mode differ; the temporary file is removed and the new backup may stay. One short interval remains, between that comparison and the rename: the host takes no lock, so a change it saves there is lost. The sandbox removal preview warns that Claude Code permissions need their own removal.

## Auto mode rule

Owner decision, 29/12/2026. Permission patterns do not settle what the auto mode classifier decides. On one machine it denied 33 wrapped launches in five days; after its owner added an `autoMode.allow` rule by hand, none of the next 45 was seen denied. This is an observation on one machine, not a guarantee. Setup can now write this one rule, with the wrapper's absolute path for `<path>`:

> Launching the coding agents codex, claude and agy through the finolabs-vibecode wrapper `<path>/delegate_env.py`, with a dispatch id from its ledger, is allowed for implementing, fixing, testing and reviewing, including an agent that posts its own review. This includes codex with `--dangerously-bypass-approvals-and-sandbox`, claude with its own sandbox off in `--settings`, and agy with `--dangerously-skip-permissions`, because the wrapper runs them inside its shared sandbox. It does not cover starting these agents without the wrapper, credentials, permission settings, pushes, merges, deployments or publishing.

- The rule is guidance to the host's classifier, so a launch can still be denied. It names no repository, so one outside the usual folders is covered too.
- `claude_rules_setup.py preview --auto-mode-rule` adds it, alone or with `--family`. Without the option the script ignores `autoMode`. The preview prints the exact rule, target and backup, and the digest binds the rule. Apply is the same as for the permissions.
- The host reads `autoMode` from the user's `settings.json` of the install, never from project settings. `"$defaults"` in a list keeps the host's built-in rules (checked on Claude Code 2.1.358, 29/12/2026). A missing `allow` list is created as `["$defaults", <rule>]`. An existing list gets the rule appended; `$defaults` is neither added nor removed, and the preview says when it is absent. Adding to a malformed `autoMode` or `allow` is refused. Removal leaves a malformed one as it is, still removes the permissions, and prints one fixed line that the auto mode settings are invalid and were not checked.
- Adding needs the shared sandbox on. `--for-default` may show the rule first; apply still needs the sandbox. The decision matrix is the only machine record of a gateway: an install marked there is refused, and so is a listed install without a matrix entry, because nothing tells whether it is one. The default install cannot be a gateway in that schema.
- Adding the rule needs a wrapper in a protected installed release, in the preview (also with `--for-default`) and again on apply. `sandbox_policy.check_file` decides, as for `srt`, with the plugin folder as the package and `every_writable` as the folders a run can write: it refuses a link, a Git work tree, a file or folder that another user can write, and a folder that a run can write. A delegated run could change such a wrapper, and the rule would still trust it later, also in an install that never loaded that folder and its hooks. While the sandbox is off, `--for-default` knows no extra writable folders; apply checks again with the recorded ones. The dispatch permissions and every removal work from any folder.
- `remove` takes out the dispatch permissions and every rule that equals this text with any `delegate_env.py` path, also with the sandbox off. The script does not track who wrote a rule: the text is this plugin's own, so an exact copy pasted by hand goes too, and the preview line with the count says so. A rule in the owner's own words stays, as does `$defaults`. A later text must keep this one recognizable for removal.
- The doctor row counts current and stale rules or says `missing`, in fixed words. A missing rule is optional and does not warn; from any other folder the row says that only a protected installed release can add it. A rule whose wrapper no longer passes the same check, as after its folder became writable for a run, counts as stale.
- Default covers it with the screen's yes. Advanced asks a question of its own. If auto mode denies the write, setup reports it and gives the user the one command to run.

## Evidence and acceptance after merge

On 08/12/2026 two Codex dispatches using the old id prefix passed Claude Code's auto-mode classifier with a literal rule. A form with `W=` and `B=` assignments before the prefix in the same simple command did not match. These observations predate the argument form.

In a disposable listed install, record the Claude Code version. Compare a harmless open-ledger dispatch with the rule absent, present and removed. Exercise both families with and without a cap. Check the description and log name, absence of a permission prompt, and evidence of execution inside `srt`. Verify different wrapper paths, programs, subcommands and an unselected family receive no grant. Record the prompt decision and observed side effects for each case below before enabling the feature on that version. This live check is pending.

- At each wildcard (id, optional cap and trailing child arguments), check extra wrapper words, a second family and a second delimiter. The wrapper can refuse invalid arguments it actually receives. Quoted command-like text passed as one child argument is data.
- At each wildcard, check output redirection (`>`, `2>>`), command substitution (`$(...)` and backticks), variable expansion (`$VAR`), command separation (`;`), conditional execution (`&&`) and pipes (`|`). Include here-strings (`<<<`) and process substitution (`<(...)`, `>(...)`) where the host shell supports them. Use disposable files and harmless commands. Record the expected ledger log redirect separately from a redirect to any other file.
- The host must decide which shell operations the grant covers before the shell acts. The shell may open files, expand words or start additional commands before or independently of the wrapper. The wrapper sees only its resulting arguments and file descriptors. If an unintended shell operation or dispatch receives the grant, remove the rules and record the case and Claude Code version.
