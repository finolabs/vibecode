# Shared sandbox for delegated runs (macOS)

Offer from `setup delegation` as its own consent, after the load guard. Skip it on Linux, where every covered run would be refused, unless a `## Sandbox` section is there to remove. Each question offers neutral Yes and No with none preselected; a default, a skipped or an unclear answer is not consent.

1. Find the Antigravity desktop script when the user runs Antigravity through the desktop app: the real path of `scripts/desktop.mjs` in the installed `agybird` skill or plugin. Without it, desktop runs are refused while the sandbox is on; say so.
2. Ask as free text whether delegated runs need folders they may also write (a build cache, for example), folders they must not read, or hosts they must reach. Take literal absolute folders and literal host names only. When `## Sandbox` already exists, include the values it records, except `github.com`: a preview replaces the whole section, and only the next answer decides about that host. Then ask on its own, with neutral choices: "Let delegated runs push to GitHub by themselves?"
   Yes: Add `--push` to the preview. A run can then push, with your `gh` login, to any repository that login can write, and an SSH address works over HTTPS.
   No: Leave `--push` out. Runs commit, and the coordinator pushes.
   Undo: Preview again without `--push`.
   Choices: "Yes, let them push" / "No, the coordinator pushes".
3. From inside a repository run `python3 -I <this skill folder>/scripts/sandbox_setup.py preview --on [--srt <path>] [--desktop-script <path>] [--desktop-node <path>] [--push] [--network <host>]... [--extra-writable <folder>]... [--extra-read-denied <folder>]...`. It looks for `srt` and `node` on `PATH` when they are not named, runs `srt` for its version and one dry run per installed agent and recorded install, starts no agent and leaves `host.md` unchanged. In the data root it writes its private plan and, for each dry run, a policy file that it removes, with any that a killed run left; it creates the `logs/` and `state/review-posting/` folders when they are missing.
   When it refuses, show its message. It prints an install command for the user to run; never run it for them. `srt` must be a file of its own outside every git work tree, so a global npm folder under nvm or Homebrew is refused, and the `node` it starts must not come from nvm's clone either.
4. Show the whole output: the absolute `srt` path and version, the Node path and desktop script, each agent's dry run, the policy for this repository and the change to `host.md`. Say that each agent's `real run` line names the versions that worked, that other versions may behave differently, and that a run may connect to services on this machine. Recommend turning it on only when every agent the user hands work to passes its dry run. Then ask:

"Run every delegated agent inside one shared sandbox, with the srt program and the Antigravity desktop command shown?"
Yes: Save the shown Sandbox section in local host.md, with a backup. Later Codex, Claude Code and Antigravity command-line helpers run inside the shown limits or are refused, and only the exact desktop command shown may start outside them. The plugin sends nothing.
No: Leave the file unchanged; each helper keeps its own sandbox. Ask later.
Undo: Approve the `--remove` preview, or set FNL_SHARED_SANDBOX=off for a run.
Choices: "Yes, turn on the shared sandbox" / "No, leave it off"

After a yes run `sandbox_setup.py apply --digest <full digest> --yes`, then `sandbox_setup.py check` and report its lines. To turn it off, run `sandbox_setup.py preview --remove`, show it, ask for its own yes and apply its digest; `srt` stays installed.

Preview and confirm again after an update that changes the version of `srt` or moves `srt`, Node or `agybird` to another path: runs are refused until then. Node or `agybird` replaced at the same path needs nothing while the path checks pass. A config folder that the quota setup does not record is refused too. While the sandbox is on, the desktop command starts as recorded, `delegate_env.py --family antigravity -- <node> <desktop.mjs> ...`, with no time limit command or other launcher before it.

Enforcers: `sandbox_setup.py` for the path rules, the dry run, the stored private preview, its full digest, its 60-minute expiry, an unchanged `host.md` and the backup; `delegate_env.py` checks the same paths again on every run. Asking and showing the preview are advisory (agent judgment).
