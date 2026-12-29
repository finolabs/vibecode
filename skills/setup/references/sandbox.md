# Shared sandbox for delegated runs (macOS)

The agent passes preview tokens and digests between commands. Never ask the user to type one. If the host denies the approved write, give the user one complete command to copy, with all paths and values filled in.

Offer from `setup delegation` as its own consent, after the load guard. Skip it on Linux, where every covered run would be refused, unless existing sandbox settings need removal. Each question offers neutral Yes and No with none preselected; a default, a skipped or an unclear answer is not consent.

1. Find the Antigravity desktop script when the user runs Antigravity through the desktop app: the real path of `scripts/desktop.mjs` in the installed `agybird` skill or plugin. Without it, desktop runs are refused while the sandbox is on; say so.
2. Ask as free text whether delegated runs need folders they may also write (a build cache, for example), folders they must not read, or hosts they must reach. Take literal absolute folders and literal host names only. When sandbox settings already exist, include the saved values, except `github.com`: a preview replaces all sandbox settings, and only the next answer decides about that host. Then ask on its own, with neutral choices: "Let delegated runs push to GitHub by themselves?"
   Yes: Add `--push` to the preview. A run can then push, with your `gh` login, to any repository that login can write, and an SSH address works over HTTPS.
   No: Leave `--push` out. Runs commit, and the coordinator pushes.
   Undo: Preview again without `--push`.
   Choices: "Yes, let them push" / "No, the coordinator pushes".
3. From inside a repository run `python3 -I <this skill folder>/scripts/sandbox_setup.py preview --on [--srt <path>] [--desktop-script <path>] [--desktop-node <path>] [--push] [--network <host>]... [--extra-writable <folder>]... [--extra-read-denied <folder>]...`. It looks for `srt` and `node` on `PATH` when they are not named, runs `srt` for its version and one dry run per installed agent and recorded install, starts no agent and leaves machine settings unchanged. In the data root it writes its private plan and, for each dry run, a policy file that it removes, with any that a killed run left; it creates the `logs/` and `state/review-posting/` folders when they are missing. `--extra-writable` refuses a folder that contains, equals or lies inside the `plugins` folder of a recorded Claude Code install.
   When it refuses, show its message. It prints an install command for the user to run; never run it for them. `srt` must be a file of its own outside every git work tree, so a global npm folder under nvm or Homebrew is refused, and the `node` it starts must not come from nvm's clone either.
4. Show the whole output: the absolute `srt` path and version, the Node path and desktop script, each agent's dry run, the policy for this repository and the change to the sandbox settings. Say that each agent's `real run` line names the versions that worked, that other versions may behave differently, and that a run may connect to services on this machine. Recommend turning it on only when every agent the user hands work to passes its dry run. Then ask:

"Run every delegated agent inside one shared sandbox, with the srt program and the Antigravity desktop command shown?"
Yes: Save the shown sandbox settings with a backup. The target is the `sandbox` area after conversion and the `## Sandbox` section on a legacy install. Later Codex, Claude Code and Antigravity command-line helpers run inside the shown limits or are refused, and only the exact desktop command shown may start outside them. The plugin sends nothing.
No: Leave the file unchanged; each helper keeps its own sandbox. Ask later.
Undo: Approve the `--remove` preview, or set FNL_SHARED_SANDBOX=off for a run.
Choices: "Yes, turn on the shared sandbox" / "No, leave it off"

Tell the user before asking that every wrapped Claude Code run starts with a self-test. It makes one short call on the fast model with their account, up to three calls when the login needs renewal. One of those calls runs outside the sandbox. When it fails, the run is refused (advisory, agent judgment).

After a yes run `sandbox_setup.py apply --digest <full digest> --yes`, then `sandbox_setup.py check` and report its lines. On Claude Code, offer the dispatch permissions and the auto mode rule below as soon as the sandbox is on.

Before turning it off, preview removal of the dispatch and auto mode rules below for each Claude install that has them (advisory, agent judgment). Then run `sandbox_setup.py preview --remove`, show it, ask for its own yes and apply its digest; `srt` stays installed.

Preview and confirm again after an update that changes the version of `srt` or moves `srt`, Node or `agybird` to another path: runs are refused until then. Node or `agybird` replaced at the same path needs nothing while the path checks pass. A config folder that the quota setup does not record is refused too. While the sandbox is on, the desktop command starts as recorded, `FNL_DISPATCH_ID=<id> delegate_env.py --hard-cap-minutes <minutes> --family antigravity -- <node> <desktop.mjs> ...`, with no time limit command or other launcher before it.

Enforcers: `sandbox_setup.py` for the path rules, the dry run, the stored private preview, its full digest, its 60-minute expiry, unchanged machine settings and the backup; `delegate_env.py` checks the same paths again on every run. Asking and showing the preview are advisory (agent judgment).

## Claude Code dispatch permissions

In Default, show the preview for the coordinating Claude Code install in the shared sandbox row. Include Codex and headless Antigravity only when Default turns those families on for delegation. Use `preview --for-default` with the install and family options below, so the rules can be shown before the sandbox is on. The Default yes covers the displayed rules. Apply after the sandbox is on. In Advanced, offer the add step with the sandbox on and ask the separate question below (advisory, agent judgment). Offer removal even with the sandbox off. For the default Claude Code install omit `--install`. For a listed install pass `--install <claude install name>` to each preview.

Run `python3 -I <this skill folder>/scripts/claude_rules_setup.py preview [--install <name>] --family <family>` for the selected families (Codex and headless Antigravity). Repeat `--family` for both. Show the rules to add, with and without a hard cap. Show the target and backup as printed. If the preview reports no change, there is nothing to apply.

"Allow dispatches for <families> through the wrapper shown, without a Claude Code permission prompt?"
Yes: Add the shown rules to this install. Each rule names this wrapper and one family, followed by a dispatch id, an optional cap, and the command name with `exec` (Codex) or `-p` (headless Antigravity). A coordinator may choose the remaining child arguments, including a sandbox bypass flag. The wrapper checks the dispatch id and executable and refuses a bypass outside `srt`. Claude Code controls permission for shell operations around the wrapper.
No: Keep the current permissions.
Undo: Preview removal of all this plugin's dispatch permissions and auto mode rules in this install, including stale ones, then confirm.
Choices: "Yes, add the rules" / "No, keep current permissions"

Offer both choices with neither preselected. After the approved screen or Advanced yes, run `python3 -I <this skill folder>/scripts/claude_rules_setup.py apply --digest <full digest> --yes` with the current digest. If auto mode denies this operation, report that setup left the rules unapplied and give the user that one command with the actual path and digest to run. In Default, if another approved writer changed the same settings file, preview again and apply only when the rules and target still match the approved screen. For removal, run `claude_rules_setup.py remove [--install <name>]`, show the target and removal counts, and apply its digest only after a separate yes. A changed target or expired preview requires a fresh preview and yes.

## Claude Code auto mode rule

Claude Code's auto mode can deny a wrapped launch because of its bypass flag, even with the permissions above. This rule tells the auto mode classifier that such a launch is allowed. It is guidance: a launch can still be denied. It names no repository, so it also covers one outside the usual folders.

Add `--auto-mode-rule` to the preview above, or use it without `--family` for this rule alone. The preview prints the exact rule, the target and the backup, and says whether it creates `autoMode.allow` or the list already lacks `$defaults`. The script writes only to the user's `settings.json` of that install. It adds the rule only for a wrapper in a protected installed release, one that no delegated run or other user could change; run setup from one. It must be in the `plugins` folder of a recorded Claude Code install, where the sandbox denies every run to write. The dispatch permissions and every removal work from any folder. It also refuses an install the decision matrix records as a gateway, and a listed install the matrix does not hold. Also leave out an install that the host config describes as behind a gateway (advisory, agent judgment).

In Default, show this preview with `--for-default` for each listed Claude Code install except a gateway. The script keeps one preview at a time, so after the sandbox is on, preview and apply install by install, only while rule and target match the approved screen. In Advanced, with the sandbox on, ask this separate question for each install, with neither choice preselected:

"Let Claude Code's auto mode start codex, claude and agy through the wrapper shown, in this install?"
Yes: Add the shown rule to `autoMode.allow` in the file shown, with a backup. Auto mode may then start these agents without asking you, to implement, fix, test and review, and to post their own reviews, in any repository. The rule covers their bypass flags because the wrapper runs them inside the shared sandbox. It does not cover pushes, merges, deployments, publishing, credentials or permission settings. Claude Code can still deny a launch.
No: Keep the current auto mode settings. Claude Code may ask or deny as it does now.
Undo: Run the removal preview above for this install, then confirm.
Choices: "Yes, add the auto mode rule" / "No, keep current auto mode settings"

Apply with the same `apply --digest <full digest> --yes` command. If auto mode denies the write, report that the rule was not added and give the user that one command, filled in, to run. `claude auto-mode config` prints the configuration in use. Removal takes this rule out together with the dispatch permissions, also with the sandbox off, and leaves `$defaults` and every other rule. It takes every rule with exactly this plugin's text, for any wrapper path, also one pasted by hand. If the auto mode settings are invalid, removal leaves them as they are, says they were not checked, and still removes the permissions.
