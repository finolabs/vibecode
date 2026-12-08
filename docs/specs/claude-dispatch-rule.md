# Claude Code dispatch permissions

Owner decision, 08/12/2026, for 0.4.0. Claude Code's auto-mode classifier can deny a headless dispatch when it sees a sandbox bypass flag. The coordinator supplies that flag visibly. The wrapper starts the child inside `srt` or refuses the bypass. Setup offers a separate permission decision for users who want these runs to proceed without a prompt.

## Rule forms

Setup substitutes this installation's absolute resolved delegate skill wrapper for W, and the confirmed absolute Codex and Antigravity executable paths from the canonical host config for C and A. Paths must consist entirely of literal rule characters. Each chosen family gets its direct and capped forms.

```text
Bash(python3 -I W --dispatch-id * --family codex -- C exec *)
Bash(python3 -I W --dispatch-id * --hard-cap-minutes * --family codex -- C exec *)
Bash(python3 -I W --dispatch-id * --family antigravity -- A -p *)
Bash(python3 -I W --dispatch-id * --hard-cap-minutes * --family antigravity -- A -p *)
```

The interpreter, script and family are literal. No wildcard precedes the script or separates the delimiter from the executable. Only the child arguments follow the fixed subcommand. The wrapper validates the id against its unused ledger start and checks the actual first child executable against the family's recorded program before spawning. This check is necessary because a permission wildcard can cover multiple words. An unexpected launcher is refused even if its arguments name the expected executable. For the parsed family, a value supplied through a wildcard can start at most that family's recorded program. Only Claude Code sees which permission rule matched. The live check below verifies that the host binds the grant to the intended family and fixed subcommand.

The wrapper supplies the id to the child's existing `FNL_DISPATCH_ID` readers. A different inherited id is refused. Existing commands with an inherited id remain supported. Setup uses only the direct CLI programs. The recorded desktop interpreter and script, and a ZCode executable recorded under `## ZCode`, can use the argument form through their normal permission flow. Shell functions retain their legacy prefix form. For a cap of 1–1440 minutes, the wrapper starts a process group, sends TERM at its monotonic deadline and KILL after a ten-second grace, and records `ended` with exit `hard_cap`. The wrapper returns 124 for a timeout. On macOS it requests idle-sleep prevention for the capped child with a fixed `/usr/bin/caffeinate -i -w <pid>` invocation. Failure to start the helper leaves the cap in force.

## Consent and undo

Offer the preview only while the canonical shared sandbox is on. Target the default Claude Code settings or the config folder of one listed Claude install. The add preview prints only new rules. Removal previews a count and selects exact rules for the requested families. Neither preview writes host settings. Apply requires an explicit yes and the full preview digest, rechecks the sandbox, target, selected rules and settings file, and refuses previews older than one hour. Back up existing settings before changing them and preserve unrelated values. Remove rules before disabling the sandbox or relocating the install. After a manual configuration change, the wrapper continues to refuse bypass flags outside `srt`.

## Evidence and acceptance after merge

On 08/12/2026 two Codex dispatches using the old id prefix passed Claude Code's auto-mode classifier with a literal rule. A form with `W=` and `B=` assignments before the prefix in the same simple command did not match. These observations predate the argument form.

In a disposable listed install, record the Claude Code version. Compare a harmless open-ledger dispatch with the rule absent, present and removed. Exercise both families with and without a cap. Check the description and log name, absence of a permission prompt, and evidence of execution inside `srt`. Verify different wrapper paths, programs, subcommands and an unselected family receive no grant. Include extra wrapper words and a child argument containing command-like text. If the host grants another form, remove the rules and record the host version and failed case before enabling the feature there.
