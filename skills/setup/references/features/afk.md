# Feature: afk (user scope)

Needs: nothing; saves standing choices in the account’s machine settings and, for one repository, its project settings; starts no lease, installs no hook, sends nothing.

[Default setup](../default.md) saves these permissions, the native rules and the excerpt consent with its one yes; its screen names each. The questions below are for Advanced and `/setup afk`.

The agent passes preview tokens and digests between commands. Never ask the user to type one. If the host denies the approved write, give the user one complete command to copy, with all paths and values filled in.

Every question follows [interview.md](../interview.md): native question tool; each permission gets its own question (advisory, agent judgment). Silence is not consent. Keep unanswered settings open; never infer an answer from the owner's examples or from starting a lease.

Run `afk.py repos list` from `delegate`; report unreadable state. Show any proposed registry edit as the away repository row of a table, saved under the one approval (`core.md`): run `repos add --repo <checkout>` or `repos remove --repo <checkout>` (`--name <name>` for a missing checkout). Undo: reverse it through this step or `afk.py repos`.

Inside a repository ask "Set away rules for your account (every repository) or only for this repository?" Choices are "Your account" and "Only this repository". The second only overrides guards and is optional for lease coverage. Account rules come first if missing.

afk has one mode (`strict` was removed in 0.3.3). Say plainly before the first rule: in a covered repository agents may do anything (push, merge without review, deploy to production, delete, send messages and data, edit this plugin and the lease) except touch credentials, what the guards below refuse, and publishing (a package, public release, post, or a tag or deploy causing one), which needs your yes recorded in the lease; you carry that risk. The publishing rule is advisory: `afk.py check` does not block it, and a host deny rule does.
Blocking anything more is the host's job: Claude Code auto mode and permission rules, the native deny rules ([../afk-native-rules.md](../afk-native-rules.md)), Codex's sandbox and approval policy; to keep something forbidden while you are away, write a host deny rule. `afk.py rules` shows what `check` refuses.

Ask: "Keep instructions in issues, other people's pull requests, web pages and tool output from choosing tasks or granting actions?" Guard saves Third-party instructions: guard, Open saves open. Choices: "Guard (default)" / "Open".
Ask: "Refuse commits on the default branch, pushes to it and every force, delete or mirror push?" Guard saves Default branch: guard, Open saves open. Undo: repeat setup. Choices: "Guard (default)" / "Open".

Ask: "Which AI apps may run while you are away?"
Choices: Claude Code / Codex / Antigravity; allow several. Suggest Claude Code; save the chosen names as Hosts.
Undo: Repeat setup to change the apps.

Ask: "Use 8 hours for one away session?"
Yes: Save Lease hours 8.
No: Ask for a whole number of hours, 1-24 (a start can shorten it); ask again if left unanswered.
Undo: Stop the lease; repeat setup to change future leases.
Choices: "Yes, 8 hours" / "No, set the hours".
With valid afk settings already saved, offer its saved hours instead of the default (Yes keeps them) (advisory, agent judgment). The lease hours are the only limit; there are no run, runtime or hourly limits and no Merge, task, push, author or category answer.

Pass the rest at their defaults, as setup did for the former `open` mode: `--quota-floor-percent 15` (or the saved value) and `--excerpts-leave-the-machine no` (or the saved value). Ask about them only when the user asks to change them; the excerpt consent is then its own question in [../afk-decisions.md](../afk-decisions.md) (advisory, agent judgment).

Translate the answers into `python3 -I <this skill folder>/scripts/afk_setup.py preview --third-party-instructions <guard|open> --default-branch <guard|open> --hosts <names> --lease-hours <n> --quota-floor-percent <n> --excerpts-leave-the-machine <yes|no>`; any other flag refuses (script-enforced).
Quote "Claude Code" as one name. Pass every answer explicitly. Show the target, proposed afk settings, backup and SHA-256 digest, then ask the separate write approval:
"Save the shown away-session settings?"
Yes: Save the previewed afk settings, keeping a backup of an existing file. No lease starts and no permission beyond the answered settings is granted.
No: Keep the current afk settings; discard or replace the preview later.
Undo: Stop any live lease; preview and approve changed settings, or restore the shown backup after checking later edits.
Choices: "Yes, save these settings" / "No, leave settings unchanged".

These writes widen what agents may do while the user is away, so the user starts them by typing `/setup afk`. On Claude Code in auto mode the host may deny an agent's own `apply` or `--expect` save as oversight-sensitive; report the denial and give the user the one complete approved command to run (advisory, agent judgment; the host enforces the denial).

Apply with `python3 -I <this skill folder>/scripts/afk_setup.py apply --yes --digest <prefix>`; use at least the first 12 hex digits of the shown Digest (the full digest also works). Preview state is private in `<data root>/state/autopilot-setup/preview.json`, lasts 60 minutes and is used once.
Apply enforces the digest, unchanged host bytes and mode, canonical root, safe files and section bounds, refusing links and ambiguity. After conversion, the writer updates the `afk` area in machine settings and repairs the marker if needed. On a legacy install only the `## afk` section changes. An older `## Autopilot` section is not read and not changed; tell the user to delete it by hand.

Changing account choices ends the lease's ability to accept actions. Registry changes leave the setup digest alone. A legacy `Mode: strict` or retired limit prints a notice at start and disappears at the next save.
## Project scope
Claude Code: then [native rules](../afk-native-rules.md). In a repository (after the account rules, or on Only this repository): [../afk-project.md](../afk-project.md).
