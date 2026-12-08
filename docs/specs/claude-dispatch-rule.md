# Claude Code dispatch permissions

Status: accepted; owner decision for 0.4.0; live Claude Code matching pending after merge.

Owner decision, 08/12/2026, for 0.4.0. Claude Code's auto-mode classifier can deny a headless dispatch when it sees a sandbox bypass flag. The coordinator supplies that flag visibly. The wrapper starts the child inside `srt` or refuses the bypass. Setup offers a separate permission decision for users who want these runs to proceed without a prompt.

## Rule forms

Setup substitutes this installation's absolute resolved delegate skill wrapper for W, and the confirmed absolute Codex and Antigravity executable paths from the canonical host config for C and A. Paths must consist entirely of literal rule characters. Each chosen family gets its direct and capped forms.

```text
Bash(python3 -I W --family codex --dispatch-id * -- C exec *)
Bash(python3 -I W --family codex --dispatch-id * --hard-cap-minutes * -- C exec *)
Bash(python3 -I W --family antigravity --dispatch-id * -- A -p *)
Bash(python3 -I W --family antigravity --dispatch-id * --hard-cap-minutes * -- A -p *)
```

Each rule fixes the interpreter, wrapper and family before the first wildcard. The child delimiter, recorded executable and subcommand are adjacent literals. A wildcard can span several words. The argument-id form requires the family first, one value per wrapper option and a single delimiter. The wrapper refuses reserved wrapper options in child arguments and checks the first child executable against the literal family's recorded path and its confirmed target before launch. The remaining child arguments are variable.

The wrapper checks the id against its unused ledger start and supplies it to the child's existing `FNL_DISPATCH_ID` readers. A different inherited id is refused. Existing commands with an inherited id remain supported, including the separately recorded desktop interpreter and script and shell-function launchers. A ZCode executable recorded under `## ZCode` can use the argument form through its normal permission flow. For a cap of 1–1440 minutes, the wrapper starts a process group, sends TERM at its monotonic deadline and KILL after a ten-second grace, and records `ended` with exit `hard_cap`. The wrapper returns 124 for a timeout. On macOS it requests idle-sleep prevention for the capped child with a fixed `/usr/bin/caffeinate -i -w <pid>` invocation. Failure to start the helper leaves the cap in force.

## Consent and undo

Adding requires the canonical shared sandbox to be on. Target the default Claude Code settings or one listed install. The add preview shows only new rules for the selected families and rechecks their executable records on apply. Removal previews a count across both families in the chosen install. It recognizes the original id-first grammar and the family-first grammar, including rules for former wrapper and executable paths, even after the sandbox is turned off. Both operations require an explicit yes and the full preview digest within one hour. Apply rechecks the target, settings hash and mode, backs up existing settings, and preserves unrelated values. The sandbox removal preview warns that Claude Code permissions need their own removal.

## Evidence and acceptance after merge

On 08/12/2026 two Codex dispatches using the old id prefix passed Claude Code's auto-mode classifier with a literal rule. A form with `W=` and `B=` assignments before the prefix in the same simple command did not match. These observations predate the argument form.

In a disposable listed install, record the Claude Code version. Compare a harmless open-ledger dispatch with the rule absent, present and removed. Exercise both families with and without a cap. Check the description and log name, absence of a permission prompt, and evidence of execution inside `srt`. Verify different wrapper paths, programs, subcommands and an unselected family receive no grant. Record the prompt decision and observed side effects for each case below before enabling the feature on that version. This live check is pending.

- At each wildcard (id, optional cap and trailing child arguments), check extra wrapper words, a second family and a second delimiter. The wrapper can refuse invalid arguments it actually receives. Quoted command-like text passed as one child argument is data.
- At each wildcard, check output redirection (`>`, `2>>`), command substitution (`$(...)` and backticks), variable expansion (`$VAR`), command separation (`;`), conditional execution (`&&`) and pipes (`|`). Include here-strings (`<<<`) and process substitution (`<(...)`, `>(...)`) where the host shell supports them. Use disposable files and harmless commands. Record the expected ledger log redirect separately from a redirect to any other file.
- The host must decide which shell operations the grant covers before the shell acts. The shell may open files, expand words or start additional commands before or independently of the wrapper. The wrapper sees only its resulting arguments and file descriptors. If an unintended shell operation or dispatch receives the grant, remove the rules and record the case and Claude Code version.
